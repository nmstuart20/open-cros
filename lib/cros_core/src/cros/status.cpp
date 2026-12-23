#include "cros/status.h"

#include <cmath>
#include <cstdio>

#include "cros/dsp.h"
#include "cros/input_meter.h"

namespace cros {

void formatSignedTenths(char* out, std::size_t cap, float value) {
  if (cap == 0) return;
  if (!std::isfinite(value)) {
    std::snprintf(out, cap, "?");
    return;
  }
  long t = std::lround(value * 10.0f);
  const char sign = t < 0 ? '-' : '+';
  if (t < 0) t = -t;
  std::snprintf(out, cap, "%c%ld.%ld", sign, t / 10, t % 10);
}

std::size_t formatStatusLine(char* out, std::size_t cap, const StatusView& v) {
  if (cap == 0) return 0;
  const ControlOutput& c = v.control;

  char target[16] = "-";
  char now[16] = "off";
  char ceil[16];
  char maxg[16];
  char lim[16];
  char peak[16];
  if (c.step > 0) formatSignedTenths(target, sizeof(target), c.target_gain_db);
  if (!v.gain_silent) formatSignedTenths(now, sizeof(now), v.gain_now_db);
  formatSignedTenths(ceil, sizeof(ceil), v.ceiling_dbfs);
  formatSignedTenths(maxg, sizeof(maxg), v.max_gain_db);
  formatSignedTenths(lim, sizeof(lim), linearToDb(v.min_limiter_gain));
  if (v.peak_out_lsb > 0) {
    formatSignedTenths(peak, sizeof(peak),
                       static_cast<float>(lsbToDbfsTenths(v.peak_out_lsb)) /
                           10.0f);
  } else {
    std::snprintf(peak, sizeof(peak), "silent");
  }

  const char* cal_part = v.cal == CalStatus::kOk ? "OK" : calStatusName(v.cal);
  if (v.cal_ignored) cal_part = "ignored";
  int n = std::snprintf(
      out, cap,
      "ctl %s step %ld/%ld %s dB now %s%s | out %s (%s) | slider %ld/%ld | "
      "cal %s ceil %s dBFS max %s dB | codec %s hp %s | lim %s dB | "
      "out pk %s%s clip %lu",
      controlStateName(c.state), static_cast<long>(c.step),
      static_cast<long>(c.step_count), target, now, v.gain_silent ? "" : " dB",
      c.muted ? "MUTED" : "ON", muteReasonName(c.reason),
      static_cast<long>(c.raw), static_cast<long>(c.filtered), cal_part, ceil,
      maxg, v.codec_ok ? "OK" : "FAIL", v.codec_hp_muted ? "muted" : "on", lim,
      peak, v.peak_out_lsb > 0 ? " dBFS" : "",
      static_cast<unsigned long>(v.clipped_samples));
  if (n < 0) {
    out[0] = '\0';
    return 0;
  }
  const std::size_t written = static_cast<std::size_t>(n);
  return written < cap ? written : cap - 1;
}

}  // namespace cros
