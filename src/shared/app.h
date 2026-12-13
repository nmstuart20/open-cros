// Phase 1 firmware shared by the normal and fixture targets:
//   front mic (I2S2 left) -> DC block -> slider gain -> limiter -> hard clip
//   -> SGTL5000 right headphone channel (I2S1); left channel silent.
// Both input meters stay on USB serial.
#pragma once

namespace app {

// Extra serial commands for a target (the fixture's calibration commands).
// Gets one trimmed line; returns true if it handled it.
using CommandHook = bool (*)(const char* line);

void setup(CommandHook extra_commands = nullptr);
void loop();

}  // namespace app
