// Hardware-independent input metering for the I2S2 microphone bring-up.
//
// No Arduino or Teensy headers. Compiled by both the Teensy targets and the
// native host tests.
#pragma once

#include <cstddef>
#include <cstdint>

namespace cros {

// Both mic breakouts (SPH0645 on the bench) share BCLK, WS and DATA on
// I2S2. SEL picks the slot each mic drives: SEL to GND -> left slot ->
// channel 0, SEL to 3.3 V -> right slot -> channel 1.
enum class MicSlot : uint8_t {
  kFront = 0,  // left slot, SEL -> GND
  kRear = 1,   // right slot, SEL -> 3.3 V
};
constexpr std::size_t kMicSlotCount = 2;

constexpr std::size_t channelIndex(MicSlot slot) {
  return static_cast<std::size_t>(slot);
}
const char* micSlotName(MicSlot slot);

// 16-bit samples: full scale is 32768 LSB (0 dBFS).
constexpr int32_t kFullScaleLsb = 32768;

// A window whose largest |sample| is at or below this many LSB is reported as
// "unfitted". With the 100 kOhm pull-down, an empty slot reads exactly zero.
// A fitted mic's noise floor (about -91 dBFS RMS) still toggles the low bit
// of the truncated 16-bit sample, so it never produces a whole window of
// zeros. Raise this only if bench evidence shows the empty slot is not
// exactly zero.
constexpr int32_t kUnfittedMaxPeakLsb = 0;

// Per-window statistics for one channel. Not thread-safe: the firmware
// updates it from the audio interrupt and snapshots it with interrupts
// masked.
class PeakAccumulator {
 public:
  void add(const int16_t* samples, std::size_t count);
  // Records an audio update that delivered no block for this channel.
  void addMissingBlock();
  void reset();

  int32_t peakLsb() const { return peak_lsb_; }  // 0..32768
  uint32_t sampleCount() const { return samples_; }
  uint32_t missingBlocks() const { return missing_blocks_; }

 private:
  int32_t peak_lsb_ = 0;
  uint32_t samples_ = 0;
  uint32_t missing_blocks_ = 0;
};

enum class ChannelState : uint8_t {
  kNoData,    // no samples arrived in the window (audio not running)
  kUnfitted,  // samples arrived and all were at or below kUnfittedMaxPeakLsb
  kLevel,     // a real level; see peak_dbfs_tenths
};

struct ChannelReading {
  ChannelState state = ChannelState::kNoData;
  int32_t peak_lsb = 0;
  int32_t peak_dbfs_tenths = 0;  // valid only when state == kLevel
  bool clipped = false;          // peak reached the 16-bit rails
  uint32_t samples = 0;
  uint32_t missing_blocks = 0;
};

ChannelReading evaluate(const PeakAccumulator& acc);

// Peak in dBFS. Returns a very large negative value for 0 LSB.
float lsbToDbfs(int32_t peak_lsb);
// Peak in tenths of a dB, rounded to nearest. 0 LSB maps to kSilentDbfsTenths.
constexpr int32_t kSilentDbfsTenths = -9999;
int32_t lsbToDbfsTenths(int32_t peak_lsb);

// Formats one human-readable meter line without floating-point printf, e.g.
//   "front  -42.3 dBFS      | rear  unfitted         | missed 0"
// Always NUL-terminates when cap > 0. Returns the number of characters
// written, excluding the terminator.
std::size_t formatMeterLine(char* out, std::size_t cap,
                            const ChannelReading& front,
                            const ChannelReading& rear,
                            uint32_t missed_blocks_total);

// Fires once per period using unsigned millisecond timestamps, tolerating
// 32-bit wraparound. Does not try to catch up after a long stall.
class PeriodicTimer {
 public:
  explicit PeriodicTimer(uint32_t period_ms) : period_ms_(period_ms) {}
  void start(uint32_t now_ms) { last_ms_ = now_ms; }
  bool due(uint32_t now_ms);

 private:
  uint32_t period_ms_;
  uint32_t last_ms_ = 0;
};

}  // namespace cros
