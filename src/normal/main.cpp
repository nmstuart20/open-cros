// Wearable firmware target. Prompt 1: input-only bring-up meters.
// Prompt 2 adds the fixed-gain route, limiter and mute controls here.
#include <Arduino.h>

#include "../shared/bringup.h"

void setup() { bringup::setup(); }
void loop() { bringup::loop(); }
