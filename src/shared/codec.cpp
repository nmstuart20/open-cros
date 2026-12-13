#include "codec.h"

#include <Audio.h>
#include <Wire.h>

#include "cros/calibration.h"

namespace codec {

namespace {
AudioControlSGTL5000 g_sgtl;
bool g_ok = false;
bool g_hp_muted = true;
}  // namespace

void earlyMute() {
  Wire.begin();
  // volume(left, right) writes CHIP_ANA_HP_CTRL only. The one-argument
  // volume() would unmute the headphones as a side effect, so it is never
  // used here.
  g_sgtl.volume(0.0f, 0.0f);  // -51.5 dB
  g_sgtl.muteHeadphone();
  g_hp_muted = true;
}

bool begin(uint8_t hp_register) {
  // enable() leaves the headphone output muted and sourced from line-in.
  g_ok = g_sgtl.enable();
  if (!g_ok) return false;
  // Every write below keeps the mute bit set (the library keeps
  // CHIP_ANA_CTRL in a shadow copy that already has HP muted).
  g_ok = g_sgtl.muteHeadphone() &&
         g_sgtl.headphoneSelect(AUDIO_HEADPHONE_DAC) &&  // analog bypass off
         g_sgtl.muteLineout() &&
         g_sgtl.volume(cros::codecHpVolumeArgument(hp_register),
                       cros::codecHpVolumeArgument(hp_register));
  g_hp_muted = true;
  return g_ok;
}

bool setHeadphoneMuted(bool muted) {
  if (muted) {
    if (g_hp_muted) return true;
    // On a failed write the state is unknown: keep reporting it unmuted and
    // rely on the digital mute, which the caller has already applied.
    if (!g_sgtl.muteHeadphone()) {
      g_ok = false;
      return false;
    }
    g_hp_muted = true;
    return true;
  }
  if (!g_ok) return false;  // never unmute a codec that has failed
  if (!g_hp_muted) return true;
  if (!g_sgtl.unmuteHeadphone()) {
    g_ok = false;
    return false;
  }
  g_hp_muted = false;
  return true;
}

bool ok() { return g_ok; }
bool headphoneMuted() { return g_hp_muted; }

}  // namespace codec
