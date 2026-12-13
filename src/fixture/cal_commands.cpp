#include "cal_commands.h"

#include <Arduino.h>

#include <cstdlib>
#include <cstring>

#include "../shared/calibration_store.h"
#include "cros/calibration.h"
#include "cros/limits.h"
#include "cros/status.h"

#ifndef CROS_FIXTURE_BUILD
#error "calibration commands belong to the fixture target only"
#endif

namespace fixture {

namespace {

void show() {
  cros::Calibration cal;
  const cros::CalStatus st = calstore::load(&cal);
  if (st != cros::CalStatus::kOk) {
    Serial.printf("# cal %s\n", cros::calStatusName(st));
    return;
  }
  char ceil[16], maxg[16], codec[16];
  cros::formatSignedTenths(ceil, sizeof(ceil), cal.ceiling_dbfs);
  cros::formatSignedTenths(maxg, sizeof(maxg), cal.max_gain_db);
  cros::formatSignedTenths(codec, sizeof(codec), cal.codec_hp_db);
  Serial.printf("# cal OK | ceiling %s dBFS | max gain %s dB | codec hp %s dB "
                "| '%s'\n", ceil, maxg, codec, cal.label);
}

// Parses one float; returns false if the text is not a complete number.
bool parseFloat(const char* s, const char** end, float* out) {
  char* e = nullptr;
  const float v = std::strtof(s, &e);
  if (e == s || (*e != ' ' && *e != '\0')) return false;
  *out = v;
  *end = e;
  return true;
}

void set(const char* args) {
  cros::Calibration cal;
  const char* p = args;
  if (!parseFloat(p, &p, &cal.ceiling_dbfs) ||
      !parseFloat(p, &p, &cal.max_gain_db)) {
    Serial.println("# usage: cal set <ceiling_dbfs> <max_gain_db> <label>");
    return;
  }
  while (*p == ' ') ++p;
  if (*p == '\0') {
    Serial.println("# a label is required (earpiece, attenuator, date)");
    return;
  }
  std::strncpy(cal.label, p, sizeof(cal.label) - 1);
  cal.label[sizeof(cal.label) - 1] = '\0';
  cal.codec_hp_db = cros::kCodecHpGainDb;
  if (cros::validateCalibration(cal) != cros::CalStatus::kOk) {
    char lo[16], hi[16], gmax[16];
    cros::formatSignedTenths(lo, sizeof(lo), cros::kCeilingDbfsMin);
    cros::formatSignedTenths(hi, sizeof(hi), cros::kCeilingDbfsMax);
    cros::formatSignedTenths(gmax, sizeof(gmax), cros::kGainDbAbsMax);
    Serial.printf("# rejected: ceiling must be %s..%s dBFS, max gain 0..%s "
                  "dB, label printable ASCII\n", lo, hi, gmax);
    return;
  }
  const cros::CalStatus st = calstore::save(cal);
  Serial.printf("# cal write: %s. Takes effect at the next boot.\n",
                cros::calStatusName(st));
  show();
}

}  // namespace

bool handleCalCommand(const char* line) {
  if (std::strncmp(line, "cal", 3) != 0) return false;
  const char* rest = line + 3;
  while (*rest == ' ') ++rest;
  if (!std::strcmp(rest, "show") || *rest == '\0') {
    show();
  } else if (!std::strcmp(rest, "clear")) {
    calstore::clear();
    Serial.println("# cal cleared. Output stays muted from the next boot.");
  } else if (!std::strncmp(rest, "set ", 4)) {
    set(rest + 4);
  } else {
    Serial.println("# cal show | cal clear | cal set <ceiling_dbfs> "
                   "<max_gain_db> <label>");
  }
  return true;
}

}  // namespace fixture
