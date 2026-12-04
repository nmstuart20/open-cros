// Bench-only fixture firmware target. Placeholder until Prompt 3 adds the
// passive-cap and limiter output tests; for now it runs the same input-only
// bring-up meters as the normal target.
#include <Arduino.h>

#include "../shared/bringup.h"

void setup() { bringup::setup(); }
void loop() { bringup::loop(); }
