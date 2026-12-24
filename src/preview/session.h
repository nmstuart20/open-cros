// Bench only. The underlying slider controller remains uncalibrated.
#pragma once

#include "cros/control.h"
#include "cros/limits.h"

namespace preview {

constexpr float kCeilingDbfs = -39.0f;
static_assert(kCeilingDbfs >= cros::kCeilingDbfsMin, "DSP would raise preview ceiling");
static_assert(kCeilingDbfs <= -39.0f, "Exceeds bench preview peak limit");
constexpr uint32_t kDurationMs = 30000;

class Session {
 public:
  bool start(uint32_t now, const cros::ControlOutput& c, bool watchdog_ok) {
    if (enabled_ || !watchdog_ok || c.state != cros::ControlState::kArmed ||
        c.reason != cros::MuteReason::kSliderDown ||
        c.raw >= cros::SliderConfig{}.mute_enter_below) return false;
    started_ = now;
    enabled_ = true;
    return true;
  }

  void cancel() { enabled_ = playing_ = false; }
  bool enabled() const { return enabled_; }

  cros::ControlOutput update(uint32_t now, cros::ControlOutput c, bool connected) {
    // Only the missing calibration may be superseded, never a fault.
    const bool ready = c.state == cros::ControlState::kArmed &&
                       c.reason == cros::MuteReason::kSliderDown;
    const bool active = c.state == cros::ControlState::kActive &&
                        c.reason == cros::MuteReason::kNoCalibration;
    if (!connected || now - started_ >= kDurationMs ||
        (!active && (!ready || playing_))) cancel();
    playing_ = enabled_ && active;
    // Reuse the controller's hysteretic steps, offset so the top is unity.
    c.target_gain_db = active ? c.target_gain_db - cros::kPreviewSpanDb : 0.0f;
    c.muted = !playing_;
    if (playing_) c.reason = cros::MuteReason::kNone;
    return c;
  }

 private:
  uint32_t started_ = 0;
  bool enabled_ = false;
  bool playing_ = false;
};

}  // namespace preview
