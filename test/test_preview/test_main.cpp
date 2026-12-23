#include <unity.h>
#include "../../src/preview/session.h"
#include "cros/dsp.h"

namespace {
struct Bench {
  cros::OutputController ctl{cros::SliderConfig{}, 0, false};
  preview::Session session;
  uint32_t now = 0;

  cros::ControlOutput hold(int raw) {
    for (int i = 0; i < 100; ++i) {
      now += 5;
      session.update(now, ctl.update(now, raw), true);
    }
    return session.update(now, ctl.output(), true);
  }

  void play() {
    TEST_ASSERT_TRUE(hold(30).muted);
    TEST_ASSERT_TRUE(session.start(now, ctl.output(), true));
    TEST_ASSERT_TRUE(session.update(now, ctl.output(), true).muted);
    auto c = hold(3690);
    TEST_ASSERT_FALSE(c.muted);
    TEST_ASSERT_EQUAL_FLOAT(0, c.target_gain_db);
  }
};

void test_requires_command_at_bottom_and_watchdog() {
  Bench b;
  TEST_ASSERT_TRUE(b.hold(3690).muted);
  TEST_ASSERT_FALSE(b.session.start(b.now, b.ctl.output(), true));
  b.hold(30);
  TEST_ASSERT_FALSE(b.session.start(b.now, b.ctl.output(), false));
  TEST_ASSERT_TRUE(b.hold(1890).muted);
  TEST_ASSERT_FALSE(b.session.start(b.now, b.ctl.output(), true));
}

void test_deadline_from_command_across_wrap() {
  Bench b;
  b.now = 0xfffff000u;
  b.play();
  const uint32_t end = b.now - 500 + 30000;
  TEST_ASSERT_FALSE(b.session.start(b.now, b.ctl.output(), true));
  TEST_ASSERT_FALSE(b.session.update(end - 1, b.ctl.output(), true).muted);
  TEST_ASSERT_TRUE(b.session.update(end, b.ctl.output(), true).muted);
  TEST_ASSERT_FALSE(b.session.enabled());
}

void test_cancel_and_disconnect_require_new_command() {
  Bench b;
  b.play();
  b.session.cancel();
  b.ctl.serialMute();
  b.hold(30);
  TEST_ASSERT_TRUE(b.hold(1890).muted);
  b.play();
  TEST_ASSERT_TRUE(b.session.update(b.now, b.ctl.output(), false).muted);
  TEST_ASSERT_TRUE(b.hold(1890).muted);
  b.play();
  TEST_ASSERT_TRUE(b.hold(30).muted);
  TEST_ASSERT_TRUE(b.hold(1890).muted);
}

void test_faults_cancel() {
  Bench b;
  b.play();
  TEST_ASSERT_TRUE(b.hold(4095).muted);
  TEST_ASSERT_FALSE(b.session.enabled());
  b.play();
  b.ctl.setAudioStalled(true);
  TEST_ASSERT_TRUE(b.hold(1890).muted);
  TEST_ASSERT_FALSE(b.session.enabled());
  b.ctl.setAudioStalled(false);
  b.play();
  b.ctl.setCodecOk(false);
  TEST_ASSERT_TRUE(b.hold(1890).muted);
  TEST_ASSERT_FALSE(b.session.enabled());
}

void test_full_scale_preview_peak() {
  cros::RouteProcessor route(cros::kSampleRateHz);
  route.setCeilingDbfs(preview::kCeilingDbfs);
  route.setGain(0, false);
  int16_t in[128], out[128];
  for (int i = 0; i < 128; ++i) in[i] = i % 2 ? 32767 : -32768;
  for (int n = 0; n < 700; ++n) route.process(in, out, 128);
  TEST_ASSERT_EQUAL_INT(327, route.takeStats().peak_out_lsb);
}
}  // namespace

void setUp() {}
void tearDown() {}
int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_requires_command_at_bottom_and_watchdog);
  RUN_TEST(test_deadline_from_command_across_wrap);
  RUN_TEST(test_cancel_and_disconnect_require_new_command);
  RUN_TEST(test_faults_cancel);
  RUN_TEST(test_full_scale_preview_peak);
  return UNITY_END();
}
