// Host tests for the input-meter library used by the Prompt 1 bring-up.
#include <unity.h>

#include <cstring>
#include <vector>

#include "cros/input_meter.h"

using namespace cros;

void setUp() {}
void tearDown() {}

static std::vector<int16_t> block(int16_t value) {
  return std::vector<int16_t>(AUDIO_BLOCK_SAMPLES, value);
}

void test_slot_mapping_front_left_rear_right() {
  TEST_ASSERT_EQUAL_UINT(0, channelIndex(MicSlot::kFront));
  TEST_ASSERT_EQUAL_UINT(1, channelIndex(MicSlot::kRear));
  TEST_ASSERT_EQUAL_STRING("front", micSlotName(MicSlot::kFront));
  TEST_ASSERT_EQUAL_STRING("rear", micSlotName(MicSlot::kRear));
}

void test_dbfs_conversion() {
  TEST_ASSERT_EQUAL_INT32(0, lsbToDbfsTenths(32768));
  TEST_ASSERT_EQUAL_INT32(0, lsbToDbfsTenths(32767));  // -0.0003 dB
  TEST_ASSERT_EQUAL_INT32(-60, lsbToDbfsTenths(16384));  // -6.02 dB
  TEST_ASSERT_EQUAL_INT32(-200, lsbToDbfsTenths(3277));  // ~-20 dB
  TEST_ASSERT_EQUAL_INT32(-903, lsbToDbfsTenths(1));     // one LSB
  TEST_ASSERT_EQUAL_INT32(kSilentDbfsTenths, lsbToDbfsTenths(0));
  TEST_ASSERT_FLOAT_WITHIN(0.01f, -6.0206f, lsbToDbfs(16384));
}

void test_peak_handles_negative_full_scale() {
  PeakAccumulator acc;
  auto b = block(0);
  b[5] = -32768;
  b[6] = 32767;
  acc.add(b.data(), b.size());
  TEST_ASSERT_EQUAL_INT32(32768, acc.peakLsb());
  ChannelReading r = evaluate(acc);
  TEST_ASSERT_EQUAL(ChannelState::kLevel, r.state);
  TEST_ASSERT_TRUE(r.clipped);
  TEST_ASSERT_EQUAL_INT32(0, r.peak_dbfs_tenths);
}

void test_positive_full_scale_is_clipped() {
  PeakAccumulator acc;
  auto b = block(32767);
  acc.add(b.data(), b.size());
  TEST_ASSERT_TRUE(evaluate(acc).clipped);
}

void test_below_full_scale_not_clipped() {
  PeakAccumulator acc;
  auto b = block(-32766);
  acc.add(b.data(), b.size());
  ChannelReading r = evaluate(acc);
  TEST_ASSERT_EQUAL(ChannelState::kLevel, r.state);
  TEST_ASSERT_FALSE(r.clipped);
}

void test_all_zero_window_is_unfitted() {
  PeakAccumulator acc;
  auto b = block(0);
  for (int i = 0; i < 86; ++i) acc.add(b.data(), b.size());  // ~250 ms
  ChannelReading r = evaluate(acc);
  TEST_ASSERT_EQUAL(ChannelState::kUnfitted, r.state);
  TEST_ASSERT_EQUAL_UINT32(86u * AUDIO_BLOCK_SAMPLES, r.samples);
}

// A fitted mic in a quiet room: truncated noise toggles between 0 and -1.
void test_one_lsb_noise_is_a_level_not_unfitted() {
  PeakAccumulator acc;
  auto b = block(0);
  b[100] = -1;
  acc.add(b.data(), b.size());
  ChannelReading r = evaluate(acc);
  TEST_ASSERT_EQUAL(ChannelState::kLevel, r.state);
  TEST_ASSERT_EQUAL_INT32(-903, r.peak_dbfs_tenths);
}

void test_peak_spans_block_boundaries() {
  PeakAccumulator acc;
  auto a = block(100);
  auto b = block(-50);
  b[AUDIO_BLOCK_SAMPLES - 1] = -2000;
  auto c = block(10);
  acc.add(a.data(), a.size());
  acc.add(b.data(), b.size());
  acc.add(c.data(), c.size());
  TEST_ASSERT_EQUAL_INT32(2000, acc.peakLsb());
  TEST_ASSERT_EQUAL_UINT32(3u * AUDIO_BLOCK_SAMPLES, acc.sampleCount());
}

void test_reset_clears_window() {
  PeakAccumulator acc;
  auto b = block(1234);
  acc.add(b.data(), b.size());
  acc.addMissingBlock();
  acc.reset();
  TEST_ASSERT_EQUAL_INT32(0, acc.peakLsb());
  TEST_ASSERT_EQUAL_UINT32(0, acc.sampleCount());
  TEST_ASSERT_EQUAL_UINT32(0, acc.missingBlocks());
  TEST_ASSERT_EQUAL(ChannelState::kNoData, evaluate(acc).state);
}

void test_no_samples_is_no_data_even_with_missing_blocks() {
  PeakAccumulator acc;
  acc.addMissingBlock();
  acc.addMissingBlock();
  ChannelReading r = evaluate(acc);
  TEST_ASSERT_EQUAL(ChannelState::kNoData, r.state);
  TEST_ASSERT_EQUAL_UINT32(2, r.missing_blocks);
}

void test_format_level_and_unfitted() {
  PeakAccumulator f, r;
  auto b = block(0);
  b[3] = 251;  // -42.3 dBFS
  f.add(b.data(), b.size());
  auto z = block(0);
  r.add(z.data(), z.size());
  char line[128];
  std::size_t n = formatMeterLine(line, sizeof(line), evaluate(f), evaluate(r), 0);
  TEST_ASSERT_EQUAL_UINT(std::strlen(line), n);
  TEST_ASSERT_NOT_NULL(std::strstr(line, "front "));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "-42.3 dBFS"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "rear unfitted"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "missed 0"));
  // An unfitted slot must not print a level.
  const char* rear = std::strstr(line, "rear ");
  TEST_ASSERT_NULL(std::strstr(rear, "dBFS"));
}

void test_format_clip_and_no_data() {
  PeakAccumulator f, r;
  auto b = block(-32768);
  f.add(b.data(), b.size());
  char line[128];
  formatMeterLine(line, sizeof(line), evaluate(f), evaluate(r), 7);
  TEST_ASSERT_NOT_NULL(std::strstr(line, "0.0 dBFS CLIP"));
  TEST_ASSERT_NULL(std::strstr(line, "-0.0"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "rear no data"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "missed 7"));
}

void test_format_columns_are_stable() {
  PeakAccumulator quiet, loud, zero;
  auto q = block(1);
  auto l = block(16384);
  auto z = block(0);
  quiet.add(q.data(), q.size());
  loud.add(l.data(), l.size());
  zero.add(z.data(), z.size());
  char a[128], b[128], c[128];
  formatMeterLine(a, sizeof(a), evaluate(quiet), evaluate(zero), 0);
  formatMeterLine(b, sizeof(b), evaluate(loud), evaluate(zero), 0);
  formatMeterLine(c, sizeof(c), evaluate(zero), evaluate(loud), 0);
  TEST_ASSERT_EQUAL_UINT(std::strlen(a), std::strlen(b));
  TEST_ASSERT_EQUAL_UINT(std::strlen(a), std::strlen(c));
}

void test_format_truncates_safely() {
  PeakAccumulator f, r;
  char tiny[10];
  std::memset(tiny, 'x', sizeof(tiny));
  std::size_t n = formatMeterLine(tiny, sizeof(tiny), evaluate(f), evaluate(r), 0);
  TEST_ASSERT_EQUAL_UINT(9, n);
  TEST_ASSERT_EQUAL_CHAR('\0', tiny[9]);
  TEST_ASSERT_EQUAL_UINT(0, formatMeterLine(tiny, 0, evaluate(f), evaluate(r), 0));
}

void test_periodic_timer() {
  PeriodicTimer t(250);
  t.start(1000);
  TEST_ASSERT_FALSE(t.due(1000));
  TEST_ASSERT_FALSE(t.due(1249));
  TEST_ASSERT_TRUE(t.due(1250));
  TEST_ASSERT_FALSE(t.due(1251));
  // Long stall: fires once, does not burst to catch up.
  TEST_ASSERT_TRUE(t.due(5000));
  TEST_ASSERT_FALSE(t.due(5001));
}

void test_periodic_timer_wraparound() {
  PeriodicTimer t(250);
  t.start(0xFFFFFF00u);
  TEST_ASSERT_FALSE(t.due(0xFFFFFFF0u));
  TEST_ASSERT_TRUE(t.due(0x000000FAu));  // 0x100 + 0xFA = 506 ms later
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_slot_mapping_front_left_rear_right);
  RUN_TEST(test_dbfs_conversion);
  RUN_TEST(test_peak_handles_negative_full_scale);
  RUN_TEST(test_positive_full_scale_is_clipped);
  RUN_TEST(test_below_full_scale_not_clipped);
  RUN_TEST(test_all_zero_window_is_unfitted);
  RUN_TEST(test_one_lsb_noise_is_a_level_not_unfitted);
  RUN_TEST(test_peak_spans_block_boundaries);
  RUN_TEST(test_reset_clears_window);
  RUN_TEST(test_no_samples_is_no_data_even_with_missing_blocks);
  RUN_TEST(test_format_level_and_unfitted);
  RUN_TEST(test_format_clip_and_no_data);
  RUN_TEST(test_format_columns_are_stable);
  RUN_TEST(test_format_truncates_safely);
  RUN_TEST(test_periodic_timer);
  RUN_TEST(test_periodic_timer_wraparound);
  return UNITY_END();
}
