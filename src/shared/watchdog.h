// i.MX RT1062 RTWDOG (WDOG3) driver. The Teensy core bundles no watchdog
// library, so this programs the registers directly.
#pragma once

#include <Arduino.h>

namespace watchdog {

// True if the last reset was caused by a watchdog. Reads and clears the
// reset status register, so call it once, early in setup().
bool takeResetWasWatchdog();

// Starts the watchdog with the given timeout. Returns false if the
// registers could not be unlocked or reconfigured.
bool begin(uint32_t timeout_ms);

void feed();

bool running();
uint32_t timeoutMs();

}  // namespace watchdog
