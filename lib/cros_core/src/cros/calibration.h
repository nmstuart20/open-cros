// Fixture-derived calibration record, stored in EEPROM by the fixture
// target and read (never written) by the normal target.
//
// No Arduino or Teensy headers. The record is versioned and CRC-checked,
// and every field is range-checked against the compile-time bounds in
// limits.h. Anything that fails leaves the normal target muted.
#pragma once

#include <cstddef>
#include <cstdint>

namespace cros {

constexpr std::size_t kCalibrationLabelSize = 24;  // including the NUL

struct Calibration {
  float ceiling_dbfs = 0.0f;   // limiter ceiling, stored in 0.1 dB
  float max_gain_db = 0.0f;    // top slider step's gain, stored in 0.1 dB
  float codec_hp_db = 0.0f;    // codec headphone gain it was measured at
  // What was measured: earpiece, attenuator, date. Printable ASCII.
  char label[kCalibrationLabelSize] = {};
};

enum class CalStatus : uint8_t {
  kOk,
  kBlank,          // erased EEPROM (all 0xFF) or never written
  kBadMagic,
  kBadVersion,
  kBadSize,
  kBadCrc,
  kOutOfRange,     // a field is outside the compile-time bounds
  kCodecMismatch,  // measured at a different codec gain than this build
};
const char* calStatusName(CalStatus s);

// magic(4) version(2) size(2) ceiling(2) max_gain(2) codec(2) reserved(2)
// label(24) crc32(4)
constexpr std::size_t kCalibrationRecordSize = 44;
constexpr uint16_t kCalibrationVersion = 1;

uint32_t crc32(const uint8_t* data, std::size_t n);

// Checks a calibration's fields against the compile-time bounds, without
// the codec-gain match. Used before writing as well as after reading.
CalStatus validateCalibration(const Calibration& cal);

// Writes kCalibrationRecordSize bytes. Returns false if cap is too small
// or the calibration does not validate.
bool encodeCalibration(const Calibration& cal, uint8_t* out, std::size_t cap);

// Decodes and fully validates a record. On kOk, *out holds the values.
// compiled_codec_hp_db is this build's codec gain (kCodecHpGainDb).
CalStatus decodeCalibration(const uint8_t* in, std::size_t n,
                            float compiled_codec_hp_db, Calibration* out);

// SGTL5000 CHIP_ANA_HP_CTRL volume field: 0x00 = +12 dB, 0.5 dB per step,
// 0x7F = -51.5 dB. Clamped to the register range.
uint8_t codecHpRegisterForDb(float db);
float codecHpDbForRegister(uint8_t reg);
// Argument for AudioControlSGTL5000::volume(left, right) that produces
// exactly `reg` (the library computes 0x7F - (uint8_t)(n * 127 + 0.499)).
float codecHpVolumeArgument(uint8_t reg);

}  // namespace cros
