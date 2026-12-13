#include "cros/control.h"

#include <cmath>

#include "cros/limits.h"

namespace cros {

int32_t gainStepCount(float max_gain_db) {
  if (max_gain_db > kGainDbAbsMax) max_gain_db = kGainDbAbsMax;
  if (max_gain_db < kGainDbMin) return 1;
  // Small epsilon so e.g. 30.0 / 2.0 lands on 15 despite float rounding.
  return 1 + static_cast<int32_t>(
                 std::floor((max_gain_db - kGainDbMin) / kGainStepDb + 1e-4f));
}

float gainForStep(int32_t step) {
  if (step < 1) step = 1;
  return kGainDbMin + static_cast<float>(step - 1) * kGainStepDb;
}

const char* controlStateName(ControlState s) {
  switch (s) {
    case ControlState::kDisarmed:
      return "DISARMED";
    case ControlState::kArmed:
      return "ARMED";
    case ControlState::kActive:
      return "ACTIVE";
    case ControlState::kFault:
      return "FAULT";
  }
  return "?";
}

const char* muteReasonName(MuteReason r) {
  switch (r) {
    case MuteReason::kNone:
      return "playing";
    case MuteReason::kSliderDown:
      return "slider down";
    case MuteReason::kNotArmed:
      return "pull slider down to arm";
    case MuteReason::kSliderFault:
      return "slider out of range";
    case MuteReason::kNoCalibration:
      return "no valid calibration";
    case MuteReason::kCodec:
      return "codec fault";
    case MuteReason::kAudioStall:
      return "audio stalled";
  }
  return "?";
}

OutputController::OutputController(const SliderConfig& config,
                                   float max_gain_db, bool calibration_valid)
    : cfg_(config),
      step_count_(gainStepCount(max_gain_db)),
      calibration_valid_(calibration_valid) {
  refreshOutput();
}

void OutputController::disarm() {
  state_ = ControlState::kDisarmed;
  step_ = 0;
  // Re-arming needs a fresh, full hold in the mute zone.
  mute_zone_timing_ = false;
}

void OutputController::serialMute() {
  disarm();
  refreshOutput();
}

void OutputController::setCodecOk(bool ok) {
  if (!ok && codec_ok_) disarm();
  codec_ok_ = ok;
  refreshOutput();
}

void OutputController::setAudioStalled(bool stalled) {
  if (stalled && !audio_stalled_) disarm();
  audio_stalled_ = stalled;
  refreshOutput();
}

int32_t OutputController::stepFromPosition(int32_t filtered,
                                           int32_t current) const {
  const float span =
      static_cast<float>(cfg_.full_travel - cfg_.mute_exit_above);
  float p = static_cast<float>(filtered - cfg_.mute_exit_above) / span *
            static_cast<float>(step_count_);
  if (p < 0.0f) p = 0.0f;
  const float top = static_cast<float>(step_count_);
  if (p > top) p = top;
  int32_t candidate = static_cast<int32_t>(std::floor(p)) + 1;
  if (candidate > step_count_) candidate = step_count_;
  if (current < 1) return candidate;  // entering active: no hysteresis
  // Step s covers [s-1, s). Move only once p is past the boundary by the
  // hysteresis margin.
  const float lo = static_cast<float>(current - 1) - cfg_.step_hysteresis;
  const float hi = static_cast<float>(current) + cfg_.step_hysteresis;
  if (p >= lo && p < hi) return current;
  return candidate;
}

const ControlOutput& OutputController::update(uint32_t now_ms, int32_t raw) {
  out_.raw = raw;

  // Fault detection on raw readings, confirmed over a few samples so a
  // single spike does not fault, but well before the filter could carry a
  // runaway reading up through the gain steps.
  if (raw > cfg_.fault_above) {
    if (out_of_range_run_ < cfg_.fault_confirm_samples) ++out_of_range_run_;
  } else {
    out_of_range_run_ = 0;
  }
  const bool fault_now = out_of_range_run_ >= cfg_.fault_confirm_samples;

  // Filter. The first in-range reading seeds it. Out-of-range readings are
  // left out, so a spike or a pending fault cannot move the gain step.
  if (raw <= cfg_.fault_above) {
    const int32_t raw_q8 = raw * 256;
    if (!have_reading_) {
      filtered_q8_ = raw_q8;
      have_reading_ = true;
    } else {
      filtered_q8_ += (raw_q8 - filtered_q8_) >> cfg_.filter_shift;
    }
  }
  const int32_t filtered = filtered_q8_ / 256;
  out_.filtered = filtered;

  // Mute zone with hysteresis.
  if (in_mute_zone_) {
    if (filtered > cfg_.mute_exit_above) in_mute_zone_ = false;
  } else {
    if (filtered < cfg_.mute_enter_below) in_mute_zone_ = true;
  }
  if (in_mute_zone_ && !fault_now) {
    if (!mute_zone_timing_) {
      mute_zone_timing_ = true;
      mute_zone_since_ms_ = now_ms;
    }
  } else {
    mute_zone_timing_ = false;
  }
  const bool held_in_mute_zone =
      mute_zone_timing_ &&
      static_cast<uint32_t>(now_ms - mute_zone_since_ms_) >= cfg_.arm_hold_ms;

  if (fault_now) {
    state_ = ControlState::kFault;
    step_ = 0;
    mute_zone_timing_ = false;
  } else {
    switch (state_) {
      case ControlState::kFault:
        // Back in range: start over, as after boot.
        disarm();
        break;
      case ControlState::kDisarmed:
        if (held_in_mute_zone && codec_ok_ && !audio_stalled_) {
          state_ = ControlState::kArmed;
        }
        break;
      case ControlState::kArmed:
        if (!in_mute_zone_) {
          state_ = ControlState::kActive;
          step_ = stepFromPosition(filtered, 0);
        }
        break;
      case ControlState::kActive:
        if (in_mute_zone_) {
          state_ = ControlState::kArmed;
          step_ = 0;
        } else {
          step_ = stepFromPosition(filtered, step_);
        }
        break;
    }
  }
  refreshOutput();
  return out_;
}

void OutputController::refreshOutput() {
  out_.state = state_;
  out_.step_count = step_count_;
  out_.step = state_ == ControlState::kActive ? step_ : 0;
  out_.target_gain_db = out_.step > 0 ? gainForStep(out_.step) : 0.0f;

  MuteReason reason = MuteReason::kNone;
  if (audio_stalled_) {
    reason = MuteReason::kAudioStall;
  } else if (!codec_ok_) {
    reason = MuteReason::kCodec;
  } else if (state_ == ControlState::kFault) {
    reason = MuteReason::kSliderFault;
  } else if (state_ == ControlState::kDisarmed) {
    reason = MuteReason::kNotArmed;
  } else if (state_ == ControlState::kArmed) {
    reason = MuteReason::kSliderDown;
  } else if (!calibration_valid_) {
    reason = MuteReason::kNoCalibration;
  }
  out_.reason = reason;
  out_.muted = reason != MuteReason::kNone;
}

}  // namespace cros
