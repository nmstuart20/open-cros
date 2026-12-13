// Wearable firmware target: the Phase 1 route with slider control.
// Reads the calibration record but can never write it, and serial can only
// mute.
#include <Arduino.h>

#include "../shared/app.h"

void setup() { app::setup(); }
void loop() { app::loop(); }
