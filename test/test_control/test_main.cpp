// Host tests for the slider controller: arming, mute zone, gain steps,
// hysteresis and faults.
#include <unity.h>

#include "cros/control.h"
#include "cros/limits.h"

using namespace cros;

namespace {

constexpr uint32_t kTickMs = 5;  // firmware samples the slider every 5 ms

// Simulated bench: holds the controller and a millisecond clock.
struct Bench {
  SliderConfig cfg;
  OutputController ctl;
  uint32_t now = 0;

  explicit Bench(bool calibrated = true, float max_gain = 30.0f)
      : ctl(cfg, max_gain, calibrated) {}

  // Holds a raw reading for ms milliseconds.
  const ControlOutput& hold(int32_t raw, uint32_t ms) {
    for (uint32_t t = 0; t < ms; t += kTickMs) {
      ctl.update(now, raw);
      now += kTickMs;
    }
    return ctl.output();
  }

  // Reading in the middle of step s.
  int32_t rawForStep(int32_t s) const {
    const float span =
        static_cast<float>(cfg.full_travel - cfg.mute_exit_above);
    const float p = static_cast<float>(s) - 0.5f;
    return cfg.mute_exit_above +
           static_cast<int32_t>(p / ctl.output().step_count * span);
  }

  // Pull down, wait to arm, then raise to `raw`.
  const ControlOutput& armAndRaise(int32_t raw) {
    hold(0, 400);
    return hold(raw, 400);
  }
};

constexpr int32_t kMid = 2000;

}  // namespace

void setUp() {}
void tearDown() {}

void test_step_math() {
  TEST_ASSERT_EQUAL_INT32(16, gainStepCount(30.0f));  // 0, 2, ..., 30
  TEST_ASSERT_EQUAL_INT32(21, gainStepCount(kGainDbAbsMax));
  TEST_ASSERT_EQUAL_INT32(21, gainStepCount(99.0f));  // clamped
  TEST_ASSERT_EQUAL_INT32(1, gainStepCount(0.0f));
  TEST_ASSERT_EQUAL_FLOAT(0.0f, gainForStep(1));
  TEST_ASSERT_EQUAL_FLOAT(30.0f, gainForStep(16));
}

void test_boots_muted_and_disarmed() {
  Bench b;
  TEST_ASSERT_TRUE(b.ctl.output().muted);
  TEST_ASSERT_EQUAL(ControlState::kDisarmed, b.ctl.output().state);
}

void test_slider_up_at_boot_stays_muted_until_pulled_down_and_raised() {
  Bench b;
  const ControlOutput& o = b.hold(kMid, 5000);
  TEST_ASSERT_TRUE(o.muted);
  TEST_ASSERT_EQUAL(MuteReason::kNotArmed, o.reason);
  TEST_ASSERT_EQUAL_INT32(0, o.step);
  b.hold(0, 400);
  TEST_ASSERT_EQUAL(ControlState::kArmed, b.ctl.output().state);
  TEST_ASSERT_TRUE(b.ctl.output().muted);
  const ControlOutput& on = b.hold(kMid, 300);
  TEST_ASSERT_FALSE(on.muted);
  TEST_ASSERT_EQUAL(ControlState::kActive, on.state);
  TEST_ASSERT_TRUE(on.step >= 1);
}

void test_brief_dip_into_mute_zone_does_not_arm() {
  Bench b;
  b.hold(kMid, 500);
  b.hold(0, 100);  // shorter than arm_hold_ms after filtering
  const ControlOutput& o = b.hold(kMid, 500);
  TEST_ASSERT_TRUE(o.muted);
  TEST_ASSERT_EQUAL(ControlState::kDisarmed, o.state);
}

void test_slider_down_mutes_and_raising_again_unmutes() {
  Bench b;
  TEST_ASSERT_FALSE(b.armAndRaise(kMid).muted);
  const ControlOutput& down = b.hold(0, 300);
  TEST_ASSERT_TRUE(down.muted);
  TEST_ASSERT_EQUAL(MuteReason::kSliderDown, down.reason);
  TEST_ASSERT_FALSE(b.hold(kMid, 300).muted);  // still armed
}

void test_serial_mute_holds_until_rearmed() {
  Bench b;
  b.armAndRaise(kMid);
  b.ctl.serialMute();
  TEST_ASSERT_TRUE(b.ctl.output().muted);
  TEST_ASSERT_TRUE(b.hold(kMid, 5000).muted);         // slider left up
  TEST_ASSERT_TRUE(b.hold(3600, 500).muted);          // moved but not down
  TEST_ASSERT_FALSE(b.armAndRaise(kMid).muted);       // deliberate re-arm
}

void test_full_travel_selects_top_step() {
  Bench b;
  const ControlOutput& o = b.armAndRaise(b.cfg.full_travel + 50);
  TEST_ASSERT_EQUAL_INT32(o.step_count, o.step);
  TEST_ASSERT_EQUAL_FLOAT(30.0f, o.target_gain_db);
}

void test_steps_follow_position() {
  Bench b;
  b.armAndRaise(b.rawForStep(1));
  for (int32_t s = 1; s <= b.ctl.output().step_count; ++s) {
    const ControlOutput& o = b.hold(b.rawForStep(s), 300);
    TEST_ASSERT_EQUAL_INT32(s, o.step);
    TEST_ASSERT_EQUAL_FLOAT(gainForStep(s), o.target_gain_db);
  }
}

void test_noise_at_step_boundary_does_not_chatter() {
  Bench b;
  // Boundary between steps 5 and 6.
  const float span =
      static_cast<float>(b.cfg.full_travel - b.cfg.mute_exit_above);
  const int32_t boundary =
      b.cfg.mute_exit_above + static_cast<int32_t>(5.0f / 16.0f * span);
  b.armAndRaise(boundary - 20);
  const int32_t settled_step = b.ctl.output().step;
  int changes = 0;
  int32_t last = settled_step;
  for (int i = 0; i < 2000; ++i) {
    const int32_t noise = (i * 7919 % 61) - 30;  // +/-30 counts
    b.ctl.update(b.now, boundary + noise);
    b.now += kTickMs;
    if (b.ctl.output().step != last) {
      ++changes;
      last = b.ctl.output().step;
    }
  }
  TEST_ASSERT_LESS_OR_EQUAL_INT(1, changes);
}

void test_noise_at_mute_boundary_does_not_chatter() {
  Bench b;
  b.armAndRaise(kMid);
  b.hold(0, 300);
  int flips = 0;
  bool last = b.ctl.output().muted;
  const int32_t centre = (b.cfg.mute_enter_below + b.cfg.mute_exit_above) / 2;
  for (int i = 0; i < 2000; ++i) {
    const int32_t noise = (i * 104729 % 101) - 50;  // +/-50 counts
    b.ctl.update(b.now, centre + noise);
    b.now += kTickMs;
    if (b.ctl.output().muted != last) {
      ++flips;
      last = b.ctl.output().muted;
    }
  }
  TEST_ASSERT_EQUAL_INT(0, flips);
}

void test_out_of_range_reading_faults_and_requires_rearm() {
  Bench b;
  b.armAndRaise(kMid);
  const ControlOutput& f = b.hold(4095, 50);  // open ground leg
  TEST_ASSERT_TRUE(f.muted);
  TEST_ASSERT_EQUAL(ControlState::kFault, f.state);
  TEST_ASSERT_EQUAL(MuteReason::kSliderFault, f.reason);
  // Back in range with the slider up: stays muted.
  TEST_ASSERT_TRUE(b.hold(kMid, 2000).muted);
  TEST_ASSERT_FALSE(b.armAndRaise(kMid).muted);
}

void test_out_of_range_faults_before_gain_can_climb() {
  Bench b;
  b.armAndRaise(b.rawForStep(2));
  const int32_t step_before = b.ctl.output().step;
  // Open ground leg: the reading jumps to the rail. Out-of-range readings
  // never reach the filter, so the step cannot rise while the fault is
  // being confirmed.
  for (uint32_t i = 0; i < b.cfg.fault_confirm_samples; ++i) {
    b.ctl.update(b.now, 4095);
    b.now += kTickMs;
    if (!b.ctl.output().muted) {
      TEST_ASSERT_EQUAL_INT32(step_before, b.ctl.output().step);
    }
  }
  TEST_ASSERT_TRUE(b.ctl.output().muted);
}

void test_single_spike_does_not_fault() {
  Bench b;
  b.armAndRaise(kMid);
  b.ctl.update(b.now, 4095);
  b.now += kTickMs;
  const ControlOutput& o = b.hold(kMid, 100);
  TEST_ASSERT_FALSE(o.muted);
  TEST_ASSERT_EQUAL(ControlState::kActive, o.state);
}

void test_open_wiper_reads_as_mute() {
  Bench b;
  b.armAndRaise(kMid);
  const ControlOutput& o = b.hold(0, 300);  // 1 MOhm pull-down -> 0
  TEST_ASSERT_TRUE(o.muted);
  TEST_ASSERT_NOT_EQUAL(ControlState::kActive, o.state);
}

void test_no_calibration_never_unmutes() {
  Bench b(/*calibrated=*/false);
  const ControlOutput& o = b.armAndRaise(kMid);
  TEST_ASSERT_TRUE(o.muted);
  TEST_ASSERT_EQUAL(MuteReason::kNoCalibration, o.reason);
  TEST_ASSERT_TRUE(b.hold(b.cfg.full_travel, 5000).muted);
}

void test_codec_failure_mutes_and_disarms() {
  Bench b;
  b.armAndRaise(kMid);
  b.ctl.setCodecOk(false);
  TEST_ASSERT_TRUE(b.ctl.output().muted);
  TEST_ASSERT_EQUAL(MuteReason::kCodec, b.ctl.output().reason);
  b.ctl.setCodecOk(true);
  TEST_ASSERT_TRUE(b.hold(kMid, 1000).muted);  // needs re-arm
  TEST_ASSERT_FALSE(b.armAndRaise(kMid).muted);
}

void test_codec_missing_at_boot_prevents_arming() {
  Bench b;
  b.ctl.setCodecOk(false);
  b.hold(0, 1000);
  TEST_ASSERT_EQUAL(ControlState::kDisarmed, b.ctl.output().state);
  TEST_ASSERT_TRUE(b.hold(kMid, 500).muted);
}

void test_audio_stall_mutes_and_disarms() {
  Bench b;
  b.armAndRaise(kMid);
  b.ctl.setAudioStalled(true);
  TEST_ASSERT_TRUE(b.ctl.output().muted);
  TEST_ASSERT_EQUAL(MuteReason::kAudioStall, b.ctl.output().reason);
  b.ctl.setAudioStalled(false);
  TEST_ASSERT_TRUE(b.hold(kMid, 1000).muted);
}

void test_millis_wraparound_during_arm_hold() {
  Bench b;
  b.now = 0xFFFFFF00u;
  TEST_ASSERT_FALSE(b.armAndRaise(kMid).muted);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_step_math);
  RUN_TEST(test_boots_muted_and_disarmed);
  RUN_TEST(test_slider_up_at_boot_stays_muted_until_pulled_down_and_raised);
  RUN_TEST(test_brief_dip_into_mute_zone_does_not_arm);
  RUN_TEST(test_slider_down_mutes_and_raising_again_unmutes);
  RUN_TEST(test_serial_mute_holds_until_rearmed);
  RUN_TEST(test_full_travel_selects_top_step);
  RUN_TEST(test_steps_follow_position);
  RUN_TEST(test_noise_at_step_boundary_does_not_chatter);
  RUN_TEST(test_noise_at_mute_boundary_does_not_chatter);
  RUN_TEST(test_out_of_range_reading_faults_and_requires_rearm);
  RUN_TEST(test_out_of_range_faults_before_gain_can_climb);
  RUN_TEST(test_single_spike_does_not_fault);
  RUN_TEST(test_open_wiper_reads_as_mute);
  RUN_TEST(test_no_calibration_never_unmutes);
  RUN_TEST(test_codec_failure_mutes_and_disarms);
  RUN_TEST(test_codec_missing_at_boot_prevents_arming);
  RUN_TEST(test_audio_stall_mutes_and_disarms);
  RUN_TEST(test_millis_wraparound_during_arm_hold);
  return UNITY_END();
}
