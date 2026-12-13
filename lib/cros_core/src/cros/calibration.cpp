#include "cros/calibration.h"

#include <cmath>
#include <cstring>

#include "cros/limits.h"

namespace cros {

namespace {

constexpr uint8_t kMagic[4] = {'C', 'R', 'C', 'L'};

void put16(uint8_t* p, uint16_t v) {
  p[0] = static_cast<uint8_t>(v & 0xFF);
  p[1] = static_cast<uint8_t>(v >> 8);
}
uint16_t get16(const uint8_t* p) {
  return static_cast<uint16_t>(p[0] | (p[1] << 8));
}
void put32(uint8_t* p, uint32_t v) {
  for (int i = 0; i < 4; ++i) p[i] = static_cast<uint8_t>(v >> (8 * i));
}
uint32_t get32(const uint8_t* p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
         (static_cast<uint32_t>(p[2]) << 16) |
         (static_cast<uint32_t>(p[3]) << 24);
}

int16_t toTenths(float v) {
  return static_cast<int16_t>(std::lround(v * 10.0f));
}
float fromTenths(uint16_t raw) {
  return static_cast<float>(static_cast<int16_t>(raw)) / 10.0f;
}

bool labelValid(const char* label) {
  for (std::size_t i = 0; i < kCalibrationLabelSize; ++i) {
    const char c = label[i];
    if (c == '\0') return true;
    if (c < 0x20 || c > 0x7E) return false;
  }
  return false;  // not terminated
}

// Field offsets.
constexpr std::size_t kOffVersion = 4;
constexpr std::size_t kOffSize = 6;
constexpr std::size_t kOffCeiling = 8;
constexpr std::size_t kOffMaxGain = 10;
constexpr std::size_t kOffCodec = 12;
constexpr std::size_t kOffLabel = 16;
constexpr std::size_t kOffCrc = kOffLabel + kCalibrationLabelSize;  // 40
static_assert(kOffCrc + 4 == kCalibrationRecordSize, "record layout");

}  // namespace

const char* calStatusName(CalStatus s) {
  switch (s) {
    case CalStatus::kOk:
      return "OK";
    case CalStatus::kBlank:
      return "blank";
    case CalStatus::kBadMagic:
      return "bad magic";
    case CalStatus::kBadVersion:
      return "bad version";
    case CalStatus::kBadSize:
      return "bad size";
    case CalStatus::kBadCrc:
      return "bad CRC";
    case CalStatus::kOutOfRange:
      return "out of range";
    case CalStatus::kCodecMismatch:
      return "codec gain mismatch";
  }
  return "?";
}

uint32_t crc32(const uint8_t* data, std::size_t n) {
  // CRC-32/ISO-HDLC (zlib), bitwise; records are tiny.
  uint32_t crc = 0xFFFFFFFFu;
  for (std::size_t i = 0; i < n; ++i) {
    crc ^= data[i];
    for (int b = 0; b < 8; ++b) {
      crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
  }
  return ~crc;
}

CalStatus validateCalibration(const Calibration& cal) {
  // NaN fails every comparison below, so check finiteness explicitly.
  if (!std::isfinite(cal.ceiling_dbfs) || !std::isfinite(cal.max_gain_db) ||
      !std::isfinite(cal.codec_hp_db)) {
    return CalStatus::kOutOfRange;
  }
  if (cal.ceiling_dbfs > kCeilingDbfsMax + 1e-3f ||
      cal.ceiling_dbfs < kCeilingDbfsMin - 1e-3f) {
    return CalStatus::kOutOfRange;
  }
  if (cal.max_gain_db > kGainDbAbsMax + 1e-3f ||
      cal.max_gain_db < kGainDbMin - 1e-3f) {
    return CalStatus::kOutOfRange;
  }
  if (cal.codec_hp_db > 12.0f + 1e-3f || cal.codec_hp_db < -51.5f - 1e-3f) {
    return CalStatus::kOutOfRange;
  }
  if (!labelValid(cal.label)) return CalStatus::kOutOfRange;
  return CalStatus::kOk;
}

bool encodeCalibration(const Calibration& cal, uint8_t* out, std::size_t cap) {
  if (cap < kCalibrationRecordSize) return false;
  if (validateCalibration(cal) != CalStatus::kOk) return false;
  std::memset(out, 0, kCalibrationRecordSize);
  std::memcpy(out, kMagic, 4);
  put16(out + kOffVersion, kCalibrationVersion);
  put16(out + kOffSize, static_cast<uint16_t>(kCalibrationRecordSize));
  put16(out + kOffCeiling, static_cast<uint16_t>(toTenths(cal.ceiling_dbfs)));
  put16(out + kOffMaxGain, static_cast<uint16_t>(toTenths(cal.max_gain_db)));
  put16(out + kOffCodec, static_cast<uint16_t>(toTenths(cal.codec_hp_db)));
  std::memcpy(out + kOffLabel, cal.label, kCalibrationLabelSize);
  out[kOffLabel + kCalibrationLabelSize - 1] = '\0';
  put32(out + kOffCrc, crc32(out, kOffCrc));
  return true;
}

CalStatus decodeCalibration(const uint8_t* in, std::size_t n,
                            float compiled_codec_hp_db, Calibration* out) {
  if (n < kCalibrationRecordSize) return CalStatus::kBadSize;
  bool blank = true;
  for (std::size_t i = 0; i < kCalibrationRecordSize; ++i) {
    if (in[i] != 0xFF) {
      blank = false;
      break;
    }
  }
  if (blank) return CalStatus::kBlank;
  if (std::memcmp(in, kMagic, 4) != 0) return CalStatus::kBadMagic;
  if (get16(in + kOffVersion) != kCalibrationVersion) {
    return CalStatus::kBadVersion;
  }
  if (get16(in + kOffSize) != kCalibrationRecordSize) {
    return CalStatus::kBadSize;
  }
  if (get32(in + kOffCrc) != crc32(in, kOffCrc)) return CalStatus::kBadCrc;

  Calibration cal;
  cal.ceiling_dbfs = fromTenths(get16(in + kOffCeiling));
  cal.max_gain_db = fromTenths(get16(in + kOffMaxGain));
  cal.codec_hp_db = fromTenths(get16(in + kOffCodec));
  std::memcpy(cal.label, in + kOffLabel, kCalibrationLabelSize);
  const CalStatus v = validateCalibration(cal);
  if (v != CalStatus::kOk) return v;
  if (std::fabs(cal.codec_hp_db - compiled_codec_hp_db) > 0.05f) {
    return CalStatus::kCodecMismatch;
  }
  if (out != nullptr) *out = cal;
  return CalStatus::kOk;
}

uint8_t codecHpRegisterForDb(float db) {
  const long reg = std::lround((12.0f - db) / 0.5f);
  if (reg < 0) return 0;
  if (reg > 0x7F) return 0x7F;
  return static_cast<uint8_t>(reg);
}

float codecHpDbForRegister(uint8_t reg) {
  if (reg > 0x7F) reg = 0x7F;
  return 12.0f - 0.5f * static_cast<float>(reg);
}

float codecHpVolumeArgument(uint8_t reg) {
  if (reg > 0x7F) reg = 0x7F;
  return static_cast<float>(0x7F - reg) / 127.0f;
}

}  // namespace cros
