#include "app.h"

#include <Arduino.h>
#include <Audio.h>

#include <cctype>
#include <cstring>

#ifdef CROS_PREVIEW_BUILD
#include "../preview/session.h"
#else
#include "calibration_store.h"
#endif
#include "codec.h"
#include "cros/calibration.h"
#include "cros/control.h"
#include "cros/input_meter.h"
#include "cros/limits.h"
#include "cros/status.h"
#include "cros/watchdog_gate.h"
#include "input_meter_tap.h"
#include "route_stream.h"
#include "watchdog.h"

#ifndef CROS_TARGET_NAME
#error "CROS_TARGET_NAME must be set by the PlatformIO environment"
#endif
#ifndef CROS_GIT_REV
#define CROS_GIT_REV "unknown"
#endif
#ifndef CROS_PLATFORM_VERSION
#define CROS_PLATFORM_VERSION "unknown"
#endif
#ifndef CROS_FRAMEWORK_VERSION
#define CROS_FRAMEWORK_VERSION "unknown"
#endif
#ifndef CROS_TOOLCHAIN_VERSION
#define CROS_TOOLCHAIN_VERSION "unknown"
#endif

using cros::MicSlot;

namespace {

// Pins used by AudioInputI2S2 on Teensy 4.1 (fixed by the SAI2 pin mux).
constexpr int kPinBclk2 = 4;
constexpr int kPinLrclk2 = 3;
constexpr int kPinRxData2 = 5;

// Pad drive for the two clock outputs (pins 3 and 4). The core's default
// (DSE 6/7, 100 MHz speed, pad 0x10B0) gives fast edges that ring on
// breadboard jumpers. A left-slot SPH0645 tolerated it, but a right-slot mic
// lost its bit-count lock: its words landed 0, 1, 2 or ~28 bits late and
// spilled into the next left word. The raw I2S probe (env i2sprobe) showed
// DSE 1, 2 and 4 at the slowest speed all give clean, locked words in both
// slots; 2 is the middle of that range. Re-check with the probe on any new
// mic cable (W7 final lead, N1 pod cable).
constexpr int kClockPadDriveStrength = 2;  // DSE, 1 (weakest) .. 7
constexpr uint32_t kClockPadConfig =
    IOMUXC_PAD_DSE(kClockPadDriveStrength) | IOMUXC_PAD_SPEED(0);

// Slider wiper (docs/wiring W4). Pin 24 / A10 avoids the audio adaptor,
// I2S2 and SD card pins.
constexpr int kPinSlider = A10;

constexpr uint32_t kSliderPeriodMs = 5;
constexpr uint32_t kMeterPeriodMs = 250;     // 4 meter lines per second
constexpr uint32_t kStatusPeriodMs = 1000;   // control status every second
constexpr uint32_t kHealthPeriodMs = 10000;  // memory/missed-block line
constexpr uint32_t kSettleMs = 500;          // ignore start-up missed blocks
constexpr uint32_t kAudioStallMs = 20;       // ~7 blocks at 128 samples
constexpr uint32_t kWatchdogTimeoutMs = 250;
// Input holds 2 blocks, the route 1, the I2S output queue up to 2.
constexpr int kAudioMemoryBlocks = 12;

// Construction order matters: AudioStream updates objects in the order they
// are constructed, so the I2S2 input comes first and the output last.
// Input channel 0 = left slot = front mic; channel 1 = right slot = rear.
AudioInputI2S2 g_mics;
InputMeterTap g_meter;
RouteStream g_route;
AudioOutputI2S g_out;
AudioConnection g_patch_front(g_mics, cros::channelIndex(MicSlot::kFront),
                              g_meter, cros::channelIndex(MicSlot::kFront));
AudioConnection g_patch_rear(g_mics, cros::channelIndex(MicSlot::kRear),
                             g_meter, cros::channelIndex(MicSlot::kRear));
AudioConnection g_patch_route_in(g_mics, cros::kRouteInputChannel, g_route, 0);
// Only the right output channel is connected; the left plays silence.
AudioConnection g_patch_route_out(g_route, 0, g_out,
                                  cros::kRouteOutputChannel);

#ifdef CROS_PREVIEW_BUILD
preview::Session g_preview;
cros::ControlOutput g_preview_output;
#else
cros::Calibration g_cal;
cros::CalStatus g_cal_status = cros::CalStatus::kBlank;
#endif
cros::OutputController* g_ctl = nullptr;  // built in setup() from g_cal
cros::ProgressGate g_wdt_gate;
cros::StallDetector g_stall(kAudioStallMs);
bool g_reset_by_watchdog = false;
bool g_watchdog_ok = false;
app::CommandHook g_hook = nullptr;

cros::PeriodicTimer g_slider_timer(kSliderPeriodMs);
cros::PeriodicTimer g_meter_timer(kMeterPeriodMs);
cros::PeriodicTimer g_status_timer(kStatusPeriodMs);
cros::PeriodicTimer g_health_timer(kHealthPeriodMs);
uint32_t g_audio_start_ms = 0;
uint32_t g_missed_total = 0;
uint32_t g_last_meter_updates = 0;
uint32_t g_loop_count = 0;
bool g_serial_was_open = false;
bool g_codec_ok_reported = false;

// Output state actually applied, so registers are written only on change.
bool g_applied_muted = true;
float g_applied_target_db = 0.0f;

char g_line[96];
std::size_t g_line_len = 0;

// True only when a host has the port open. Printing is skipped otherwise,
// so the sketch runs identically with the serial monitor disconnected.
bool serialOpen() { return static_cast<bool>(Serial); }

void printBanner() {
  char buf[16];
  Serial.println();
  Serial.println("=== Open CROS Phase 1 route ===");
  Serial.printf("target %s | git %s\n", CROS_TARGET_NAME, CROS_GIT_REV);
  Serial.printf(
      "board Teensy 4.1 | Teensyduino %d | platform teensy %s | "
      "framework-arduinoteensy %s | toolchain %s | gcc %s\n",
      TEENSYDUINO, CROS_PLATFORM_VERSION, CROS_FRAMEWORK_VERSION,
      CROS_TOOLCHAIN_VERSION, __VERSION__);
  Serial.printf("audio %lu Hz | AUDIO_BLOCK_SAMPLES %d | AudioMemory %d\n",
                static_cast<unsigned long>(AUDIO_SAMPLE_RATE_EXACT + 0.5f),
                AUDIO_BLOCK_SAMPLES, kAudioMemoryBlocks);
  Serial.printf("mics I2S2 BCLK %d | WS %d | DATA %d (pull-down) | clock pad "
                "drive %d/7 slow (0x%05lX)\n",
                kPinBclk2, kPinLrclk2, kPinRxData2, kClockPadDriveStrength,
                static_cast<unsigned long>(CORE_PIN4_PADCONFIG));
  Serial.println("slots front = left (SEL->GND) | rear = right (SEL->3.3V)");
  cros::formatSignedTenths(buf, sizeof(buf), cros::kDcBlockCutoffHz);
#ifdef CROS_PREVIEW_BUILD
  char mic_gain[16];
  cros::formatSignedTenths(mic_gain, sizeof(mic_gain),
                           cros::linearToDb(cros::kPreviewMicScale));
  Serial.printf("route front -> DC block %s Hz -> mic gain %s dB -> limiter -> "
                "slider attenuation -> hard clip -> codec RIGHT (left silent)\n",
                buf, mic_gain);
#else
  Serial.printf("route front -> DC block %s Hz -> slider gain -> limiter -> "
                "hard clip -> codec RIGHT (left silent)\n", buf);
#endif
  cros::formatSignedTenths(buf, sizeof(buf), cros::kCodecHpGainDb);
  Serial.printf("codec SGTL5000 %s | headphone gain %s dB | analog bypass "
                "off | line out muted\n",
                codec::ok() ? "OK" : "NOT FOUND (output stays muted)", buf);
#ifdef CROS_PREVIEW_BUILD
  Serial.println("BENCH PREVIEW ONLY | keep EarPod away from ears | EEPROM ignored");
  cros::formatSignedTenths(buf, sizeof(buf), preview::kCeilingDbfs);
  Serial.printf("slider -36 to 0 dB | rise 12 dB/s | %s dBFS digital ceiling | acoustic level unknown\n", buf);
  Serial.println("slider down until ARMED, type preview start, then raise (30 s max)");
#else
  if (g_cal_status == cros::CalStatus::kOk) {
    char ceil[16], maxg[16];
    cros::formatSignedTenths(ceil, sizeof(ceil), g_cal.ceiling_dbfs);
    cros::formatSignedTenths(maxg, sizeof(maxg), g_cal.max_gain_db);
    Serial.printf("calibration OK | ceiling %s dBFS | max gain %s dB | '%s'\n",
                  ceil, maxg, g_cal.label);
  } else {
    Serial.printf("calibration %s -> output stays MUTED until a valid "
                  "fixture-derived calibration is written\n",
                  cros::calStatusName(g_cal_status));
  }
#endif
  Serial.printf("slider pin %d (A10) | bottom = mute | raise after resting at "
                "the bottom to unmute\n", kPinSlider);
  Serial.printf("watchdog %s %lu ms | last reset %s\n",
                g_watchdog_ok ? "RTWDOG" : "FAILED TO START",
                static_cast<unsigned long>(watchdog::timeoutMs()),
                g_reset_by_watchdog ? "WATCHDOG" : "normal");
#ifdef CROS_FIXTURE_BUILD
  Serial.println("note fixture target: calibration commands only; output "
                 "tests arrive in Prompt 3");
#endif
  Serial.println("serial m = mute | s = status | h = help (Enter after each; "
                 "serial cannot unmute or change gain)");
  Serial.println();
}

void printHelp() {
  Serial.println("# commands (type, then Enter):");
#ifdef CROS_PREVIEW_BUILD
  Serial.println("#   preview start   authorize one 30 s bench run while ARMED");
  Serial.println("#   m | mute        cancel preview and disarm");
#else
  Serial.println("#   m | mute     mute and disarm; pull the slider down, "
                 "then raise it, to unmute");
#endif
  Serial.println("#   s | status   print the control status line now");
  Serial.println("#   h | help     this list");
#ifdef CROS_FIXTURE_BUILD
  Serial.println("#   cal show | cal clear | cal set <ceiling_dbfs> "
                 "<max_gain_db> <label>");
#endif
}

void printStatus() {
  cros::StatusView v;
#ifdef CROS_PREVIEW_BUILD
  v.control = g_preview_output;
  v.cal_ignored = true;
  v.ceiling_dbfs = preview::kCeilingDbfs;
  Serial.print(g_preview.enabled() ? "PREVIEW enabled | " : "PREVIEW locked | ");
#else
  v.control = g_ctl->output();
  v.cal = g_cal_status;
  v.ceiling_dbfs = g_cal_status == cros::CalStatus::kOk
                       ? g_cal.ceiling_dbfs
                       : cros::kCeilingDbfsMin;
  v.max_gain_db = g_cal_status == cros::CalStatus::kOk ? g_cal.max_gain_db : 0;
#endif
  v.gain_silent = g_route.gainSilent();
  v.gain_now_db = g_route.gainNowDb();
  v.codec_ok = codec::ok();
  v.codec_hp_muted = codec::headphoneMuted();
  const cros::RouteStats rs = g_route.takeStats();
  v.min_limiter_gain = rs.min_limiter_gain;
  v.peak_out_lsb = rs.peak_out_lsb;
  v.clipped_samples = rs.clipped_samples;
  char line[320];
  cros::formatStatusLine(line, sizeof(line), v);
  Serial.println(line);
}

void printHealth(uint32_t now_ms, uint32_t updates) {
  Serial.printf("# uptime %lu s | audio updates %lu | audio mem max %u/%d | "
                "missed blocks %lu | cpu max %.1f%%\n",
                static_cast<unsigned long>(now_ms / 1000),
                static_cast<unsigned long>(updates),
                static_cast<unsigned>(AudioMemoryUsageMax()),
                kAudioMemoryBlocks,
                static_cast<unsigned long>(g_missed_total),
                static_cast<double>(AudioProcessorUsageMax()));
}

void applyOutput();

void dispatchLine(const char* line) {
  if (line[0] == '\0') return;
  if (!strcmp(line, "m") || !strcmp(line, "mute")) {
    g_ctl->serialMute();
#ifdef CROS_PREVIEW_BUILD
    g_preview.cancel();
    applyOutput();
    Serial.println("# preview cancelled, MUTED");
#else
    Serial.println("# MUTED by serial; pull the slider down, then raise it, "
                   "to unmute");
#endif
    return;
  }
#ifdef CROS_PREVIEW_BUILD
  if (!strcmp(line, "preview start")) {
    if (g_preview.start(millis(), g_ctl->output(), g_watchdog_ok && serialOpen())) {
      Serial.println("# preview enabled for 30 s, raise slider to play");
    } else {
      Serial.println("# refused: need idle preview, slider down ARMED and watchdog OK");
    }
    return;
  }
#endif
  if (!strcmp(line, "s") || !strcmp(line, "status")) {
    printStatus();
    return;
  }
  if (!strcmp(line, "h") || !strcmp(line, "help") || !strcmp(line, "?")) {
    printHelp();
    return;
  }
  if (g_hook != nullptr && g_hook(line)) return;
  Serial.printf("# unknown command '%s' (h for help)\n", line);
}

void pollSerial() {
  // Return to the mute and timeout checks even under continuous input.
  for (size_t n = 0; n < sizeof(g_line) && Serial.available() > 0; ++n) {
    const int c = Serial.read();
    if (c == '\r' || c == '\n') {
      g_line[g_line_len] = '\0';
      // Trim trailing spaces; leading spaces are skipped below.
      while (g_line_len > 0 && g_line[g_line_len - 1] == ' ') {
        g_line[--g_line_len] = '\0';
      }
      const char* start = g_line;
      while (*start == ' ') ++start;
      dispatchLine(start);
      g_line_len = 0;
    } else if (g_line_len + 1 < sizeof(g_line) && std::isprint(c)) {
      g_line[g_line_len++] = static_cast<char>(c);
    }
  }
}

// Pushes the controller's decision to the codec and the DSP. Mute goes to
// the DSP first (silent within one block) and then the codec; unmute opens
// the codec while the DSP gain is still zero, then the gain ramps up.
void applyOutput() {
#ifdef CROS_PREVIEW_BUILD
  g_preview_output = g_preview.update(millis(), g_ctl->output(), serialOpen());
  const auto& c = g_preview_output;
#else
  const cros::ControlOutput& c = g_ctl->output();
#endif
  if (c.muted) {
    if (!g_applied_muted) {
      g_route.setGain(c.target_gain_db, true);
      g_applied_muted = true;
    }
    codec::setHeadphoneMuted(true);
    return;
  }
  if (g_applied_muted) {
    if (!codec::setHeadphoneMuted(false)) {
      g_ctl->setCodecOk(false);
      return;  // stays muted
    }
    g_route.setGain(c.target_gain_db, false);
    g_applied_muted = false;
    g_applied_target_db = c.target_gain_db;
    return;
  }
  if (c.target_gain_db != g_applied_target_db) {
    g_route.setGain(c.target_gain_db, false);
    g_applied_target_db = c.target_gain_db;
  }
}

void serviceMeters(uint32_t now, bool open) {
  if (!g_meter_timer.due(now)) return;
  cros::PeakAccumulator window[cros::kMicSlotCount];
  uint32_t updates = 0;
  g_meter.takeWindow(window, &updates);
  const cros::ChannelReading front =
      cros::evaluate(window[cros::channelIndex(MicSlot::kFront)]);
  const cros::ChannelReading rear =
      cros::evaluate(window[cros::channelIndex(MicSlot::kRear)]);
  if (static_cast<uint32_t>(now - g_audio_start_ms) >= kSettleMs) {
    const uint32_t missed = front.missing_blocks > rear.missing_blocks
                                ? front.missing_blocks
                                : rear.missing_blocks;
    g_missed_total += missed;
  }
  const bool stalled = updates == g_last_meter_updates;
  g_last_meter_updates = updates;
  if (!open) return;
  char line[128];
  cros::formatMeterLine(line, sizeof(line), front, rear, g_missed_total);
  Serial.print(line);
  if (stalled) Serial.print(" | AUDIO STALLED");
  Serial.println();
  if (g_health_timer.due(now)) printHealth(now, updates);
}

}  // namespace

namespace app {

void setup(CommandHook extra_commands) {
  // First: force the headphone output muted. A watchdog reset restarts the
  // Teensy but not the SGTL5000, which may still be unmuted.
  codec::earlyMute();
  g_reset_by_watchdog = watchdog::takeResetWasWatchdog();
  g_hook = extra_commands;

  // Do not wait for the serial port: the sketch must run without a host.
  Serial.begin(115200);
  // AudioInputI2S2's constructor has already muxed pins 3 and 4 to SAI2;
  // only their pad drive changes here.
  CORE_PIN3_PADCONFIG = kClockPadConfig;
  CORE_PIN4_PADCONFIG = kClockPadConfig;
  AudioMemory(kAudioMemoryBlocks);

#ifdef CROS_PREVIEW_BUILD
  g_route.setCeilingDbfs(preview::kCeilingDbfs);
  static cros::OutputController controller(
      cros::SliderConfig(), cros::kPreviewSpanDb, false);
#else
  // Calibration: without a valid record the output never unmutes, and the
  // limiter keeps its most conservative ceiling.
  g_cal_status = calstore::load(&g_cal);
  const bool calibrated = g_cal_status == cros::CalStatus::kOk;
  if (calibrated) g_route.setCeilingDbfs(g_cal.ceiling_dbfs);
  static cros::OutputController controller(
      cros::SliderConfig(), calibrated ? g_cal.max_gain_db : 0.0f, calibrated);
#endif
  g_route.setGain(0.0f, true);
  g_ctl = &controller;

  analogReadResolution(12);
  analogReadAveraging(8);

  // Codec: enable() takes ~0.5 s and leaves the headphone output muted.
  const bool codec_ok =
      codec::begin(cros::codecHpRegisterForDb(cros::kCodecHpGainDb));
  g_ctl->setCodecOk(codec_ok);
  g_codec_ok_reported = codec_ok;

  g_watchdog_ok = watchdog::begin(kWatchdogTimeoutMs);

  const uint32_t now = millis();
  g_audio_start_ms = now;
  g_slider_timer.start(now);
  g_meter_timer.start(now);
  g_status_timer.start(now);
  g_health_timer.start(now);
  g_serial_was_open = serialOpen();
  if (g_serial_was_open) printBanner();
}

void loop() {
  ++g_loop_count;
  const uint32_t now = millis();

  // Audio stall: mute immediately from here, and stop feeding the
  // watchdog (the gate sees no audio progress) so the board resets.
  const bool was_stalled = g_stall.stalled();
  const bool stalled = g_stall.update(now, g_route.updates());
  if (stalled != was_stalled) g_ctl->setAudioStalled(stalled);
  // A failed codec write (here or in applyOutput) mutes and disarms.
  if (codec::ok() != g_codec_ok_reported) {
    g_codec_ok_reported = codec::ok();
    g_ctl->setCodecOk(g_codec_ok_reported);
  }

  if (g_slider_timer.due(now)) {
    g_ctl->update(now, analogRead(kPinSlider));
  }
  applyOutput();

  if (g_wdt_gate.shouldFeed(g_loop_count, g_route.updates())) {
    watchdog::feed();
  }

  // Reprint the identity whenever a monitor attaches, since the boot banner
  // is lost if no host was listening at power-up.
  const bool open = serialOpen();
  if (open && !g_serial_was_open) printBanner();
  g_serial_was_open = open;
  if (open) pollSerial();
#ifdef CROS_PREVIEW_BUILD
  else g_line_len = 0;
#endif

  serviceMeters(now, open);
  if (g_status_timer.due(now) && open) printStatus();
}

}  // namespace app
