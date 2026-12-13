#include "calibration_store.h"

#include <Arduino.h>
#include <EEPROM.h>

#include "cros/limits.h"

namespace calstore {

namespace {
constexpr int kAddress = 0;
}  // namespace

cros::CalStatus load(cros::Calibration* out) {
  uint8_t rec[cros::kCalibrationRecordSize];
  for (std::size_t i = 0; i < sizeof(rec); ++i) {
    rec[i] = EEPROM.read(kAddress + static_cast<int>(i));
  }
  return cros::decodeCalibration(rec, sizeof(rec), cros::kCodecHpGainDb, out);
}

#ifdef CROS_FIXTURE_BUILD
cros::CalStatus save(const cros::Calibration& cal) {
  uint8_t rec[cros::kCalibrationRecordSize];
  if (!cros::encodeCalibration(cal, rec, sizeof(rec))) {
    return cros::CalStatus::kOutOfRange;
  }
  for (std::size_t i = 0; i < sizeof(rec); ++i) {
    EEPROM.update(kAddress + static_cast<int>(i), rec[i]);
  }
  return load(nullptr);
}

void clear() {
  for (std::size_t i = 0; i < cros::kCalibrationRecordSize; ++i) {
    EEPROM.update(kAddress + static_cast<int>(i), 0xFF);
  }
}
#endif

}  // namespace calstore
