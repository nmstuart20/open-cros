// Host tests for the calibration record, codec gain mapping, watchdog feed
// gate, stall detector and status line.
#include <unity.h>

#include <cmath>
#include <cstring>

#include "cros/calibration.h"
#include "cros/limits.h"
#include "cros/status.h"
#include "cros/watchdog_gate.h"

using namespace cros;

namespace {

Calibration good() {
  Calibration c;
  c.ceiling_dbfs = -12.5f;
  c.max_gain_db = 30.0f;
  c.codec_hp_db = kCodecHpGainDb;
  std::strncpy(c.label, "EarPod A 1k+10R 2027", sizeof(c.label) - 1);
  return c;
}

void encodeGood(uint8_t* rec) {
  TEST_ASSERT_TRUE(encodeCalibration(good(), rec, kCalibrationRecordSize));
}

// Rewrites the CRC after a deliberate field edit, so range checks (not the
// CRC) are what reject the record.
void reseal(uint8_t* rec) {
  const uint32_t crc = crc32(rec, kCalibrationRecordSize - 4);
  for (int i = 0; i < 4; ++i) {
    rec[kCalibrationRecordSize - 4 + i] = static_cast<uint8_t>(crc >> (8 * i));
  }
}

}  // namespace

void setUp() {}
void tearDown() {}

// --- Calibration record --------------------------------------------------------

void test_crc32_known_value() {
  const uint8_t s[] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
  TEST_ASSERT_EQUAL_HEX32(0xCBF43926u, crc32(s, sizeof(s)));
}

void test_round_trip() {
  uint8_t rec[kCalibrationRecordSize];
  encodeGood(rec);
  Calibration out;
  TEST_ASSERT_EQUAL(CalStatus::kOk,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, &out));
  TEST_ASSERT_FLOAT_WITHIN(0.01f, -12.5f, out.ceiling_dbfs);
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 30.0f, out.max_gain_db);
  TEST_ASSERT_EQUAL_STRING("EarPod A 1k+10R 2027", out.label);
}

void test_blank_eeprom_is_blank() {
  uint8_t rec[kCalibrationRecordSize];
  std::memset(rec, 0xFF, sizeof(rec));
  TEST_ASSERT_EQUAL(CalStatus::kBlank,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
}

void test_zeroed_eeprom_is_rejected() {
  uint8_t rec[kCalibrationRecordSize] = {};
  TEST_ASSERT_EQUAL(CalStatus::kBadMagic,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
}

void test_any_single_bit_flip_is_rejected() {
  uint8_t rec[kCalibrationRecordSize];
  encodeGood(rec);
  for (std::size_t i = 0; i < kCalibrationRecordSize; ++i) {
    for (int b = 0; b < 8; ++b) {
      uint8_t bad[kCalibrationRecordSize];
      std::memcpy(bad, rec, sizeof(bad));
      bad[i] ^= static_cast<uint8_t>(1 << b);
      TEST_ASSERT_NOT_EQUAL(
          CalStatus::kOk,
          decodeCalibration(bad, sizeof(bad), kCodecHpGainDb, nullptr));
    }
  }
}

void test_wrong_version_and_size_rejected() {
  uint8_t rec[kCalibrationRecordSize];
  encodeGood(rec);
  rec[4] = 2;  // version 2
  reseal(rec);
  TEST_ASSERT_EQUAL(CalStatus::kBadVersion,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
  encodeGood(rec);
  rec[6] = 40;  // size
  reseal(rec);
  TEST_ASSERT_EQUAL(CalStatus::kBadSize,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
  TEST_ASSERT_EQUAL(CalStatus::kBadSize,
                    decodeCalibration(rec, 10, kCodecHpGainDb, nullptr));
}

void test_out_of_range_fields_rejected_even_with_valid_crc() {
  uint8_t rec[kCalibrationRecordSize];
  // Ceiling 0.0 dBFS (above the -1 dBFS bound).
  encodeGood(rec);
  rec[8] = 0;
  rec[9] = 0;
  reseal(rec);
  TEST_ASSERT_EQUAL(CalStatus::kOutOfRange,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
  // Max gain +50.0 dB (above the 40 dB bound): 500 = 0x01F4.
  encodeGood(rec);
  rec[10] = 0xF4;
  rec[11] = 0x01;
  reseal(rec);
  TEST_ASSERT_EQUAL(CalStatus::kOutOfRange,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
  // Unterminated / non-printable label.
  encodeGood(rec);
  for (std::size_t i = 16; i < 40; ++i) rec[i] = 'A';
  reseal(rec);
  TEST_ASSERT_EQUAL(CalStatus::kOutOfRange,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
  encodeGood(rec);
  rec[16] = 0x07;
  reseal(rec);
  TEST_ASSERT_EQUAL(CalStatus::kOutOfRange,
                    decodeCalibration(rec, sizeof(rec), kCodecHpGainDb, nullptr));
}

void test_codec_gain_mismatch_rejected() {
  uint8_t rec[kCalibrationRecordSize];
  encodeGood(rec);
  TEST_ASSERT_EQUAL(
      CalStatus::kCodecMismatch,
      decodeCalibration(rec, sizeof(rec), kCodecHpGainDb + 0.5f, nullptr));
}

void test_encode_refuses_invalid_values() {
  uint8_t rec[kCalibrationRecordSize];
  Calibration c = good();
  c.ceiling_dbfs = -0.5f;
  TEST_ASSERT_FALSE(encodeCalibration(c, rec, sizeof(rec)));
  c = good();
  c.max_gain_db = NAN;
  TEST_ASSERT_FALSE(encodeCalibration(c, rec, sizeof(rec)));
  c = good();
  TEST_ASSERT_FALSE(encodeCalibration(c, rec, kCalibrationRecordSize - 1));
}

void test_codec_register_mapping() {
  TEST_ASSERT_EQUAL_UINT8(0x00, codecHpRegisterForDb(12.0f));
  TEST_ASSERT_EQUAL_UINT8(24, codecHpRegisterForDb(0.0f));
  TEST_ASSERT_EQUAL_UINT8(36, codecHpRegisterForDb(-6.0f));
  TEST_ASSERT_EQUAL_UINT8(0x7F, codecHpRegisterForDb(-51.5f));
  TEST_ASSERT_EQUAL_UINT8(0x7F, codecHpRegisterForDb(-90.0f));
  TEST_ASSERT_EQUAL_UINT8(0x00, codecHpRegisterForDb(20.0f));
  TEST_ASSERT_EQUAL_FLOAT(-6.0f, codecHpDbForRegister(36));
  // The Audio library computes 0x7F - (uint8_t)(n * 127 + 0.499).
  for (int reg = 0; reg <= 0x7F; ++reg) {
    const float n = codecHpVolumeArgument(static_cast<uint8_t>(reg));
    const int lib = 0x7F - static_cast<uint8_t>(n * 127.0f + 0.499f);
    TEST_ASSERT_EQUAL_INT(reg, lib);
  }
}

// --- Watchdog gate and stall detector -------------------------------------------

void test_gate_feeds_only_when_both_progress() {
  ProgressGate g;
  TEST_ASSERT_FALSE(g.shouldFeed(0, 0));  // baseline
  TEST_ASSERT_TRUE(g.shouldFeed(1, 1));
  TEST_ASSERT_FALSE(g.shouldFeed(2, 1));  // audio stalled
  TEST_ASSERT_FALSE(g.shouldFeed(3, 1));
  TEST_ASSERT_TRUE(g.shouldFeed(4, 2));   // both moved again
  TEST_ASSERT_FALSE(g.shouldFeed(4, 3));  // loop stalled
  TEST_ASSERT_FALSE(g.shouldFeed(4, 9));
  TEST_ASSERT_TRUE(g.shouldFeed(5, 10));
}

void test_gate_handles_counter_wrap() {
  ProgressGate g;
  g.shouldFeed(0xFFFFFFFFu, 0xFFFFFFFFu);
  TEST_ASSERT_TRUE(g.shouldFeed(0, 0));
}

void test_stall_detector() {
  StallDetector d(20);
  TEST_ASSERT_FALSE(d.update(0, 5));
  TEST_ASSERT_FALSE(d.update(10, 5));
  TEST_ASSERT_FALSE(d.update(20, 5));
  TEST_ASSERT_TRUE(d.update(21, 5));
  TEST_ASSERT_TRUE(d.update(500, 5));
  TEST_ASSERT_FALSE(d.update(501, 6));  // updates resumed
}

// --- Status line ---------------------------------------------------------------

void test_signed_tenths() {
  char b[16];
  formatSignedTenths(b, sizeof(b), 4.0f);
  TEST_ASSERT_EQUAL_STRING("+4.0", b);
  formatSignedTenths(b, sizeof(b), -12.34f);
  TEST_ASSERT_EQUAL_STRING("-12.3", b);
  formatSignedTenths(b, sizeof(b), -0.04f);
  TEST_ASSERT_EQUAL_STRING("+0.0", b);
}

void test_status_line_muted_and_playing() {
  StatusView v;
  v.control.muted = true;
  v.control.reason = MuteReason::kNoCalibration;
  v.control.state = ControlState::kActive;
  v.control.step = 3;
  v.control.step_count = 16;
  v.control.target_gain_db = 4.0f;
  v.cal = CalStatus::kBlank;
  v.ceiling_dbfs = kCeilingDbfsMin;
  char line[320];
  const std::size_t n = formatStatusLine(line, sizeof(line), v);
  TEST_ASSERT_EQUAL_UINT(std::strlen(line), n);
  TEST_ASSERT_NOT_NULL(std::strstr(line, "ctl ACTIVE step 3/16 +4.0 dB now off"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "out MUTED (no valid calibration)"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "cal blank"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "out pk silent"));

  v.control.muted = false;
  v.control.reason = MuteReason::kNone;
  v.cal = CalStatus::kOk;
  v.gain_silent = false;
  v.gain_now_db = 2.1f;
  v.codec_ok = true;
  v.codec_hp_muted = false;
  v.peak_out_lsb = 8000;
  formatStatusLine(line, sizeof(line), v);
  TEST_ASSERT_NOT_NULL(std::strstr(line, "now +2.1 dB"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "out ON (playing)"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "codec OK hp on"));
  TEST_ASSERT_NOT_NULL(std::strstr(line, "out pk -12.2 dBFS"));
}

void test_status_line_truncates_safely() {
  StatusView v;
  char tiny[12];
  std::memset(tiny, 'x', sizeof(tiny));
  const std::size_t n = formatStatusLine(tiny, sizeof(tiny), v);
  TEST_ASSERT_EQUAL_UINT(sizeof(tiny) - 1, n);
  TEST_ASSERT_EQUAL_CHAR('\0', tiny[sizeof(tiny) - 1]);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_crc32_known_value);
  RUN_TEST(test_round_trip);
  RUN_TEST(test_blank_eeprom_is_blank);
  RUN_TEST(test_zeroed_eeprom_is_rejected);
  RUN_TEST(test_any_single_bit_flip_is_rejected);
  RUN_TEST(test_wrong_version_and_size_rejected);
  RUN_TEST(test_out_of_range_fields_rejected_even_with_valid_crc);
  RUN_TEST(test_codec_gain_mismatch_rejected);
  RUN_TEST(test_encode_refuses_invalid_values);
  RUN_TEST(test_codec_register_mapping);
  RUN_TEST(test_gate_feeds_only_when_both_progress);
  RUN_TEST(test_gate_handles_counter_wrap);
  RUN_TEST(test_stall_detector);
  RUN_TEST(test_signed_tenths);
  RUN_TEST(test_status_line_muted_and_playing);
  RUN_TEST(test_status_line_truncates_safely);
  return UNITY_END();
}
