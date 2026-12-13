// Bench-only fixture firmware target. Runs the same route as the normal
// target, plus calibration commands. Prompt 3 adds the passive-cap and
// limiter output tests.
#include <Arduino.h>

#include "../shared/app.h"
#include "cal_commands.h"

void setup() { app::setup(fixture::handleCalCommand); }
void loop() { app::loop(); }
