// Fixture-only serial commands for the calibration record.
#pragma once

namespace fixture {

// Handles "cal show", "cal clear" and
// "cal set <ceiling_dbfs> <max_gain_db> <label...>". Returns true if the
// line was a cal command.
bool handleCalCommand(const char* line);

}  // namespace fixture
