// Human-readable control status line for the USB serial interface.
//
// No Arduino or Teensy headers; no floating-point printf.
#pragma once

#include <cstddef>
#include <cstdint>

#include "cros/calibration.h"
#include "cros/control.h"

namespace cros {

struct StatusView {
  ControlOutput control;
  bool gain_silent = true;       // output gain currently zero
  float gain_now_db = 0.0f;      // current ramped gain when not silent
  bool cal_ignored = false;  // bench preview does not read EEPROM
  CalStatus cal = CalStatus::kBlank;
  float ceiling_dbfs = 0.0f;     // limiter ceiling in use
  float max_gain_db = 0.0f;      // top step gain (from calibration)
  bool codec_ok = false;
  bool codec_hp_muted = true;
  float min_limiter_gain = 1.0f; // deepest gain reduction in the window
  int32_t peak_out_lsb = 0;      // output peak in the window
  uint32_t clipped_samples = 0;  // hard-clip events in the window
};

// Writes one line (no newline), e.g.
//   "ctl ACTIVE step 3/16 +4.0 dB now +2.1 dB | out ON | slider 1234/1230 |
//    cal OK ceil -6.0 dBFS max +30.0 dB | codec OK hp on | lim -0.0 dB |
//    out pk -12.3 dBFS clip 0"
// Always NUL-terminates when cap > 0; returns characters written.
std::size_t formatStatusLine(char* out, std::size_t cap, const StatusView& v);

// Formats a value in tenths with an explicit sign ("+4.0", "-12.3").
void formatSignedTenths(char* out, std::size_t cap, float value);

}  // namespace cros
