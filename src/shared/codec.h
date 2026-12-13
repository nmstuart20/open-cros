// SGTL5000 (Rev D audio adaptor) control with the headphone output kept
// muted until a deliberate unmute.
//
// A watchdog reset restarts the Teensy but not the SGTL5000, so the very
// first thing setup() does is force the headphone output muted.
#pragma once

#include <Arduino.h>

namespace codec {

// Mutes the headphone output and sets its volume to the minimum, before
// anything else runs. Safe to call with no adaptor fitted.
void earlyMute();

// Full codec initialisation: DAC to headphones (analog bypass off), line
// out muted, headphone gain fixed at hp_register (0.5 dB steps from +12 dB),
// headphone output left muted. Returns false if the codec did not answer.
bool begin(uint8_t hp_register);

// Mutes or unmutes the headphone output. Returns false if the write failed;
// the codec is then marked failed.
bool setHeadphoneMuted(bool muted);

bool ok();
bool headphoneMuted();

}  // namespace codec
