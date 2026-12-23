#include "codec.h"

#include <Audio.h>
#include <Wire.h>

#include "cros/calibration.h"

namespace codec {

namespace {
class HeadphoneCodec : public AudioControlSGTL5000 {
 public:
  // SGTL5000 datasheet p. 39: SELECT_HP=0 selects DAC. Teensyduino
  // 1.62 headphoneSelect(AUDIO_HEADPHONE_DAC) sets it to 1 (line-in).
  // Use the library write so later mute writes retain the corrected route.
  bool selectDacMuted() {
    return write(kAnaCtrl, (ana_ctrl | kMuteHp | kMuteLine) & ~kSelectHp) &&
           routeMatches(true);
  }

  bool routeMatches(bool muted) {
    // MUTE_LO must remain set, so a failed read (zero) cannot pass.
    const unsigned mask = kSelectHp | kMuteHp | kMuteLine;
    return (read(kAnaCtrl) & mask) == (kMuteLine | (muted ? kMuteHp : 0u));
  }

 private:
  static constexpr unsigned kAnaCtrl = 0x0024;
  static constexpr unsigned kSelectHp = 1u << 6;
  static constexpr unsigned kMuteHp = 1u << 4;
  static constexpr unsigned kMuteLine = 1u << 8;
};
HeadphoneCodec g_sgtl;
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
  // Explicitly select and verify the DAC while muted.
  g_ok = g_sgtl.enable();
  if (!g_ok) return false;
  // Every write below keeps the mute bit set (the library keeps
  // CHIP_ANA_CTRL in a shadow copy that already has HP muted).
  g_ok = g_sgtl.selectDacMuted() &&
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
    if (!g_sgtl.muteHeadphone() || !g_sgtl.routeMatches(true)) {
      g_ok = false;
      return false;
    }
    g_hp_muted = true;
    return true;
  }
  if (!g_ok) return false;  // never unmute a codec that has failed
  if (!g_hp_muted) return true;
  if (!g_sgtl.unmuteHeadphone() || !g_sgtl.routeMatches(false)) {
    g_hp_muted = g_sgtl.muteHeadphone() && g_sgtl.routeMatches(true);
    g_ok = false;
    return false;
  }
  g_hp_muted = false;
  return true;
}

bool ok() { return g_ok; }
bool headphoneMuted() { return g_hp_muted; }

}  // namespace codec
