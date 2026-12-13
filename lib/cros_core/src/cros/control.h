// Slider and output-enable control for the Phase 1 route.
//
// No Arduino or Teensy headers. The firmware samples the slider ADC on a
// fixed period and feeds each raw reading to OutputController::update(),
// which decides whether the output may play and at which gain step.
#pragma once

#include <cstddef>
#include <cstdint>

namespace cros {

// Slider wiring (docs/wiring W4): 3.3 V -> 1 kOhm -> 10 kOhm linear pot ->
// GND, wiper -> analog pin with a 1 MOhm pull-down. 12-bit ADC counts.
//   wiper at the top of travel  ~3.0 V  ~3720 counts (10k/11k of the rail)
//   open wiper or open top leg  0 V     reads as mute
//   open ground leg             3.3 V   4095, above kFaultAbove -> fault
struct SliderConfig {
  int32_t adc_max = 4095;
  // Raw readings above this are out of range (open ground leg).
  int32_t fault_above = 3950;
  // Consecutive out-of-range raw readings needed to declare a fault.
  uint32_t fault_confirm_samples = 3;
  // Mute zone with hysteresis, on the filtered reading.
  int32_t mute_enter_below = 120;
  int32_t mute_exit_above = 250;
  // Filtered reading at which the top gain step is reached.
  int32_t full_travel = 3650;
  // A step change needs the position to pass the step boundary by this
  // fraction of a step width.
  float step_hysteresis = 0.3f;
  // Exponential filter: filtered += (raw - filtered) / 2^filter_shift.
  uint32_t filter_shift = 3;
  // The slider must rest in the mute zone this long to arm.
  uint32_t arm_hold_ms = 200;
};

// Number of gain steps from kGainDbMin to max_gain_db in kGainStepDb steps
// (at least 1).
int32_t gainStepCount(float max_gain_db);
// Gain of step 1..count.
float gainForStep(int32_t step);

enum class ControlState : uint8_t {
  kDisarmed,  // waiting to see the slider rest in the mute zone
  kArmed,     // slider in the mute zone; raising it enables output
  kActive,    // output enabled at `step`
  kFault,     // slider reading out of range; muted until back in range
};
const char* controlStateName(ControlState s);

// Why the output is muted, for status reporting. kNone when playing.
enum class MuteReason : uint8_t {
  kNone,
  kSliderDown,     // armed, slider in the mute zone
  kNotArmed,       // boot, serial mute or recovery: pull the slider down
  kSliderFault,    // out-of-range reading
  kNoCalibration,  // no valid fixture-derived calibration
  kCodec,          // codec missing or a codec write failed
  kAudioStall,     // audio updates stopped
};
const char* muteReasonName(MuteReason r);

struct ControlOutput {
  bool muted = true;
  MuteReason reason = MuteReason::kNotArmed;
  ControlState state = ControlState::kDisarmed;
  int32_t step = 0;          // 0 when not active, else 1..step_count
  int32_t step_count = 0;
  float target_gain_db = 0;  // valid when step > 0
  int32_t raw = 0;
  int32_t filtered = 0;
};

class OutputController {
 public:
  // max_gain_db comes from the calibration (clamped to the compile-time
  // bound). Without a valid calibration the output never unmutes.
  OutputController(const SliderConfig& config, float max_gain_db,
                   bool calibration_valid);

  // Feed one raw ADC reading taken at now_ms.
  const ControlOutput& update(uint32_t now_ms, int32_t raw);

  // Mutes and disarms. The slider must rest in the mute zone again before
  // it can unmute. There is deliberately no serial unmute.
  void serialMute();
  // Codec missing or failed: mute and disarm.
  void setCodecOk(bool ok);
  // Audio updates stopped: mute and disarm.
  void setAudioStalled(bool stalled);

  const ControlOutput& output() const { return out_; }

 private:
  void disarm();
  int32_t stepFromPosition(int32_t filtered, int32_t current) const;
  void refreshOutput();

  SliderConfig cfg_;
  int32_t step_count_;
  bool calibration_valid_;
  bool codec_ok_ = true;
  bool audio_stalled_ = false;

  bool have_reading_ = false;
  int32_t filtered_q8_ = 0;  // filtered reading, 8 fractional bits
  uint32_t out_of_range_run_ = 0;
  bool in_mute_zone_ = true;
  bool mute_zone_timing_ = false;
  uint32_t mute_zone_since_ms_ = 0;

  ControlState state_ = ControlState::kDisarmed;
  int32_t step_ = 0;
  ControlOutput out_;
};

}  // namespace cros
