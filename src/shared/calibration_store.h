// EEPROM storage for the fixture-derived calibration record.
//
// The normal target only loads. Writing and clearing are compiled only
// into the fixture target (CROS_FIXTURE_BUILD).
#pragma once

#include "cros/calibration.h"

namespace calstore {

// Reads and validates the record against this build's codec gain.
cros::CalStatus load(cros::Calibration* out);

#ifdef CROS_FIXTURE_BUILD
// Validates, encodes and writes. Returns the status of reading it back.
cros::CalStatus save(const cros::Calibration& cal);
// Erases the record (reads back as blank).
void clear();
#endif

}  // namespace calstore
