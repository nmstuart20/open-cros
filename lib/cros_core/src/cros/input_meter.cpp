#include "cros/input_meter.h"

#include <cmath>
#include <cstdio>

namespace cros {

const char* micSlotName(MicSlot slot) {
  switch (slot) {
    case MicSlot::kFront:
      return "front";
    case MicSlot::kRear:
      return "rear";
  }
  return "?";
}

void PeakAccumulator::add(const int16_t* samples, std::size_t count) {
  int32_t peak = peak_lsb_;
  for (std::size_t i = 0; i < count; ++i) {
    int32_t v = samples[i];
    if (v < 0) v = -v;  // -32768 becomes 32768; fits in int32_t
    if (v > peak) peak = v;
  }
  peak_lsb_ = peak;
  samples_ += static_cast<uint32_t>(count);
}

void PeakAccumulator::addMissingBlock() { ++missing_blocks_; }

void PeakAccumulator::reset() {
  peak_lsb_ = 0;
  samples_ = 0;
  missing_blocks_ = 0;
}

float lsbToDbfs(int32_t peak_lsb) {
  if (peak_lsb <= 0) return -1.0e9f;
  return 20.0f * std::log10(static_cast<float>(peak_lsb) /
                            static_cast<float>(kFullScaleLsb));
}

int32_t lsbToDbfsTenths(int32_t peak_lsb) {
  if (peak_lsb <= 0) return kSilentDbfsTenths;
  return static_cast<int32_t>(std::lround(lsbToDbfs(peak_lsb) * 10.0f));
}

ChannelReading evaluate(const PeakAccumulator& acc) {
  ChannelReading r;
  r.peak_lsb = acc.peakLsb();
  r.samples = acc.sampleCount();
  r.missing_blocks = acc.missingBlocks();
  if (r.samples == 0) {
    r.state = ChannelState::kNoData;
    return r;
  }
  if (r.peak_lsb <= kUnfittedMaxPeakLsb) {
    r.state = ChannelState::kUnfitted;
    return r;
  }
  r.state = ChannelState::kLevel;
  r.peak_dbfs_tenths = lsbToDbfsTenths(r.peak_lsb);
  r.clipped = r.peak_lsb >= kFullScaleLsb - 1;
  return r;
}

namespace {

// Writes the channel field padded to a fixed width so columns line up.
// Example outputs: " -42.3 dBFS", " -0.0 dBFS CLIP", "unfitted", "no data".
void formatChannel(char* out, std::size_t cap, const ChannelReading& r) {
  switch (r.state) {
    case ChannelState::kNoData:
      std::snprintf(out, cap, "%-16s", "no data");
      return;
    case ChannelState::kUnfitted:
      std::snprintf(out, cap, "%-16s", "unfitted");
      return;
    case ChannelState::kLevel: {
      int32_t t = r.peak_dbfs_tenths;
      const char* sign = t < 0 ? "-" : " ";
      if (t < 0) t = -t;
      char level[24];
      std::snprintf(level, sizeof(level), "%s%ld.%ld dBFS%s", sign,
                    static_cast<long>(t / 10), static_cast<long>(t % 10),
                    r.clipped ? " CLIP" : "");
      std::snprintf(out, cap, "%16s", level);
      return;
    }
  }
  std::snprintf(out, cap, "%-16s", "?");
}

}  // namespace

std::size_t formatMeterLine(char* out, std::size_t cap,
                            const ChannelReading& front,
                            const ChannelReading& rear,
                            uint32_t missed_blocks_total) {
  if (cap == 0) return 0;
  char f[32];
  char r[32];
  formatChannel(f, sizeof(f), front);
  formatChannel(r, sizeof(r), rear);
  int n = std::snprintf(out, cap, "front %s | rear %s | missed %lu", f, r,
                        static_cast<unsigned long>(missed_blocks_total));
  if (n < 0) {
    out[0] = '\0';
    return 0;
  }
  std::size_t written = static_cast<std::size_t>(n);
  return written < cap ? written : cap - 1;
}

bool PeriodicTimer::due(uint32_t now_ms) {
  if (static_cast<uint32_t>(now_ms - last_ms_) < period_ms_) return false;
  last_ms_ = now_ms;
  return true;
}

}  // namespace cros
