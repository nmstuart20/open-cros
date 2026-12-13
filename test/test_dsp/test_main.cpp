// Host tests for the Phase 1 route DSP: DC blocker, gain ramp, limiter and
// hard clip.
#include <unity.h>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <vector>

#include "cros/dsp.h"
#include "cros/limits.h"

using namespace cros;

namespace {

constexpr float kFs = kSampleRateHz;
constexpr std::size_t kBlock = AUDIO_BLOCK_SAMPLES;
constexpr float kPi = 3.14159265f;

// SPH0645 DC offset seen on the bench, in 16-bit LSB.
constexpr int16_t kMicOffset = -1848;

std::vector<int16_t> sine(std::size_t n, float freq, float amp_lsb,
                          int16_t offset = 0, std::size_t phase0 = 0) {
  std::vector<int16_t> v(n);
  for (std::size_t i = 0; i < n; ++i) {
    const float s = amp_lsb * std::sin(2.0f * kPi * freq *
                                       static_cast<float>(i + phase0) / kFs);
    long x = std::lround(s) + offset;
    if (x > 32767) x = 32767;
    if (x < -32768) x = -32768;
    v[i] = static_cast<int16_t>(x);
  }
  return v;
}

// Runs a whole buffer through the processor in fixed-size blocks.
std::vector<int16_t> run(RouteProcessor& p, const std::vector<int16_t>& in,
                         std::size_t block = kBlock) {
  std::vector<int16_t> out(in.size());
  for (std::size_t i = 0; i < in.size(); i += block) {
    const std::size_t n = std::min(block, in.size() - i);
    p.process(in.data() + i, out.data() + i, n);
  }
  return out;
}

int32_t peakAbs(const std::vector<int16_t>& v, std::size_t from = 0) {
  int32_t m = 0;
  for (std::size_t i = from; i < v.size(); ++i) {
    const int32_t a = std::abs(static_cast<int32_t>(v[i]));
    if (a > m) m = a;
  }
  return m;
}

// Processor already playing at target_db with the ramp settled.
RouteProcessor settled(float ceiling_dbfs, float target_db) {
  RouteProcessor p(kFs);
  p.setCeilingDbfs(ceiling_dbfs);
  p.setGain(target_db, false);
  std::vector<int16_t> quiet(static_cast<std::size_t>(kFs * 3), kMicOffset);
  run(p, quiet);
  return p;
}

}  // namespace

void setUp() {}
void tearDown() {}

// --- DC blocker --------------------------------------------------------------

void test_dc_blocker_removes_offset_without_startup_step() {
  DcBlocker dc(kDcBlockCutoffHz, kFs);
  const float offset = kMicOffset / 32768.0f;
  float first = dc.process(offset);
  TEST_ASSERT_EQUAL_FLOAT(0.0f, first);  // primed: no step from zero
  float y = 0;
  for (int i = 0; i < 44100; ++i) y = dc.process(offset);
  TEST_ASSERT_FLOAT_WITHIN(1e-6f, 0.0f, y);
}

void test_dc_blocker_passes_speech_band() {
  DcBlocker dc(kDcBlockCutoffHz, kFs);
  float peak = 0;
  for (int i = 0; i < 44100; ++i) {
    const float x = 0.5f * std::sin(2 * kPi * 1000.0f * i / kFs) - 0.056f;
    const float y = dc.process(x);
    if (i > 22050 && std::fabs(y) > peak) peak = std::fabs(y);
  }
  TEST_ASSERT_FLOAT_WITHIN(0.005f, 0.5f, peak);  // within 0.1 dB at 1 kHz
}

// --- Silence and full scale --------------------------------------------------

void test_silence_in_gives_silence_out() {
  // A constant input (the mic's DC offset, or digital zero) must leave
  // nothing after the DC blocker, even at high gain.
  RouteProcessor p = settled(-6.0f, 20.0f);
  auto out = run(p, std::vector<int16_t>(kBlock * 20, kMicOffset));
  TEST_ASSERT_LESS_OR_EQUAL_INT32(1, peakAbs(out));
  RouteProcessor q(kFs);
  q.setCeilingDbfs(-6.0f);
  q.setGain(20.0f, false);
  auto zeros_out = run(q, std::vector<int16_t>(kBlock * 1000, 0));
  TEST_ASSERT_EQUAL_INT32(0, peakAbs(zeros_out));
}

void test_full_scale_square_never_exceeds_ceiling() {
  for (float ceiling : {-1.0f, -6.0f, -20.0f, -40.0f}) {
    RouteProcessor p = settled(ceiling, kGainDbAbsMax);
    std::vector<int16_t> sq(static_cast<std::size_t>(kFs));
    for (std::size_t i = 0; i < sq.size(); ++i) {
      sq[i] = ((i / 22) % 2) ? int16_t(32767) : int16_t(-32768);  // ~1 kHz
    }
    auto out = run(p, sq);
    TEST_ASSERT_LESS_OR_EQUAL_INT32(ceilingLsb(ceiling), peakAbs(out));
  }
}

void test_positive_and_negative_full_scale_steps() {
  RouteProcessor p = settled(-6.0f, kGainDbAbsMax);
  std::vector<int16_t> in(kBlock * 40, 0);
  for (std::size_t i = 0; i < kBlock * 10; ++i) in[i] = 32767;
  for (std::size_t i = kBlock * 20; i < kBlock * 30; ++i) in[i] = -32768;
  auto out = run(p, in);
  const int32_t lim = ceilingLsb(-6.0f);
  TEST_ASSERT_LESS_OR_EQUAL_INT32(lim, peakAbs(out));
  // The limiter, not the clip, should be doing the work.
  bool hit_pos = false, hit_neg = false;
  for (int16_t s : out) {
    if (s >= lim - 2) hit_pos = true;
    if (s <= -lim + 2) hit_neg = true;
  }
  TEST_ASSERT_TRUE(hit_pos);
  TEST_ASSERT_TRUE(hit_neg);
}

void test_ceiling_is_clamped_to_compile_time_bounds() {
  RouteProcessor p(kFs);
  p.setCeilingDbfs(0.0f);
  TEST_ASSERT_EQUAL_FLOAT(kCeilingDbfsMax, p.ceilingDbfs());
  p.setCeilingDbfs(-90.0f);
  TEST_ASSERT_EQUAL_FLOAT(kCeilingDbfsMin, p.ceilingDbfs());
}

void test_default_ceiling_is_most_conservative() {
  RouteProcessor p(kFs);
  TEST_ASSERT_EQUAL_FLOAT(kCeilingDbfsMin, p.ceilingDbfs());
}

void test_ceiling_lsb_never_rounds_up() {
  for (float db = -40.0f; db <= -1.0f; db += 0.1f) {
    const float lin = static_cast<float>(ceilingLsb(db)) / 32767.0f;
    TEST_ASSERT_TRUE(linearToDb(lin) <= db + 1e-4f);
  }
}

// --- Gain ramp, mute and abrupt changes ----------------------------------------

void test_starts_muted_and_silent() {
  RouteProcessor p(kFs);
  p.setCeilingDbfs(-6.0f);
  auto out = run(p, sine(kBlock * 50, 1000, 8000, kMicOffset));
  TEST_ASSERT_EQUAL_INT32(0, peakAbs(out));
  TEST_ASSERT_TRUE(p.ramp().silent());
}

void test_gain_rise_is_rate_limited_from_silence() {
  GainRamp r(kGainRiseDbPerS, kGainRampFloorDb, kFs);
  r.setTarget(kGainDbAbsMax, false);  // full-travel jump
  float start, step;
  const float block_s = kBlock / kFs;
  float prev_db = kGainRampFloorDb;
  for (int b = 0; b < 2000; ++b) {
    r.beginBlock(kBlock, &start, &step);
    const float db = r.currentDb();
    TEST_ASSERT_TRUE(db <= prev_db + kGainRiseDbPerS * block_s + 1e-3f);
    prev_db = db;
  }
  TEST_ASSERT_FLOAT_WITHIN(1e-3f, kGainDbAbsMax, r.currentDb());
  // Reaching +40 dB from the -60 dB floor takes 100 dB / 40 dB/s = 2.5 s.
}

void test_gain_samples_have_no_step_inside_a_block() {
  GainRamp r(kGainRiseDbPerS, kGainRampFloorDb, kFs);
  r.setTarget(20.0f, false);
  float start, step;
  float last_end = 0.0f;
  for (int b = 0; b < 100; ++b) {
    r.beginBlock(kBlock, &start, &step);
    TEST_ASSERT_FLOAT_WITHIN(1e-6f, last_end, start);  // continuous
    last_end = start + step * kBlock;
  }
}

void test_decrease_and_mute_apply_within_one_block() {
  RouteProcessor p = settled(-6.0f, 20.0f);
  p.setGain(10.0f, false);
  float start, step;
  // Peek through a copy of the ramp: the next block must end at 10 dB.
  GainRamp copy = p.ramp();
  copy.beginBlock(kBlock, &start, &step);
  TEST_ASSERT_FLOAT_WITHIN(1e-3f, 10.0f, copy.currentDb());

  p.setGain(10.0f, true);
  auto in = sine(kBlock * 10, 1000, 8000, kMicOffset);
  std::vector<int16_t> out(in.size());
  p.process(in.data(), out.data(), kBlock);  // fade-out block
  p.process(in.data() + kBlock, out.data() + kBlock, in.size() - kBlock);
  TEST_ASSERT_TRUE(p.ramp().silent());
  for (std::size_t i = kBlock; i < out.size(); ++i) {
    TEST_ASSERT_EQUAL_INT16(0, out[i]);
  }
}

void test_abrupt_gain_changes_respect_ceiling() {
  RouteProcessor p = settled(-10.0f, 0.0f);
  auto in = sine(static_cast<std::size_t>(kFs * 4), 440, 20000, kMicOffset);
  std::vector<int16_t> out(in.size());
  const float targets[] = {40, 0, 40, 10, 0, 40, 2, 38};
  std::size_t i = 0, k = 0;
  while (i < in.size()) {
    if ((i / kBlock) % 40 == 0) p.setGain(targets[k++ % 8], false);
    const std::size_t n = std::min(kBlock, in.size() - i);
    p.process(in.data() + i, out.data() + i, n);
    i += n;
  }
  TEST_ASSERT_LESS_OR_EQUAL_INT32(ceilingLsb(-10.0f), peakAbs(out));
}

void test_gain_target_is_clamped() {
  RouteProcessor p = settled(-6.0f, 500.0f);
  TEST_ASSERT_FLOAT_WITHIN(1e-3f, kGainDbAbsMax, p.ramp().currentDb());
}

// --- Block boundaries ----------------------------------------------------------

void test_block_size_does_not_change_settled_output() {
  RouteProcessor a = settled(-6.0f, 12.0f);
  RouteProcessor b = settled(-6.0f, 12.0f);
  auto in = sine(kBlock * 64, 997, 12000, kMicOffset);
  auto out_a = run(a, in, kBlock);
  // Uneven partitions: 1, 7, 16, 100, ... samples.
  std::vector<int16_t> out_b(in.size());
  const std::size_t sizes[] = {1, 7, 16, 100, 128, 33};
  std::size_t i = 0, k = 0;
  while (i < in.size()) {
    const std::size_t n = std::min(sizes[k++ % 6], in.size() - i);
    b.process(in.data() + i, out_b.data() + i, n);
    i += n;
  }
  for (std::size_t j = 0; j < in.size(); ++j) {
    TEST_ASSERT_EQUAL_INT16(out_a[j], out_b[j]);
  }
}

void test_stats_report_peak_and_limiting() {
  RouteProcessor p = settled(-6.0f, 40.0f);
  p.takeStats();
  run(p, sine(kBlock * 40, 1000, 20000, kMicOffset));
  RouteStats s = p.takeStats();
  TEST_ASSERT_LESS_OR_EQUAL_INT32(ceilingLsb(-6.0f), s.peak_out_lsb);
  TEST_ASSERT_TRUE(s.min_limiter_gain < 0.1f);  // heavy limiting
  TEST_ASSERT_EQUAL_UINT32(kBlock * 40, s.samples);
  RouteStats empty = p.takeStats();
  TEST_ASSERT_EQUAL_UINT32(0, empty.samples);
}

void test_routing_constants_front_to_right() {
  TEST_ASSERT_EQUAL_UINT(0, kRouteInputChannel);    // I2S2 left = front
  TEST_ASSERT_EQUAL_UINT(1, kRouteOutputChannel);   // codec right
  TEST_ASSERT_EQUAL_UINT(0, kSilentOutputChannel);  // codec left silent
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_dc_blocker_removes_offset_without_startup_step);
  RUN_TEST(test_dc_blocker_passes_speech_band);
  RUN_TEST(test_silence_in_gives_silence_out);
  RUN_TEST(test_full_scale_square_never_exceeds_ceiling);
  RUN_TEST(test_positive_and_negative_full_scale_steps);
  RUN_TEST(test_ceiling_is_clamped_to_compile_time_bounds);
  RUN_TEST(test_default_ceiling_is_most_conservative);
  RUN_TEST(test_ceiling_lsb_never_rounds_up);
  RUN_TEST(test_starts_muted_and_silent);
  RUN_TEST(test_gain_rise_is_rate_limited_from_silence);
  RUN_TEST(test_gain_samples_have_no_step_inside_a_block);
  RUN_TEST(test_decrease_and_mute_apply_within_one_block);
  RUN_TEST(test_abrupt_gain_changes_respect_ceiling);
  RUN_TEST(test_gain_target_is_clamped);
  RUN_TEST(test_block_size_does_not_change_settled_output);
  RUN_TEST(test_stats_report_peak_and_limiting);
  RUN_TEST(test_routing_constants_front_to_right);
  return UNITY_END();
}
