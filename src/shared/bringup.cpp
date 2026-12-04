#include "bringup.h"

#include <Arduino.h>
#include <Audio.h>

#include "cros/input_meter.h"
#include "input_meter_tap.h"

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
// Listed here for the banner only; the library configures them.
constexpr int kPinBclk2 = 4;
constexpr int kPinLrclk2 = 3;
constexpr int kPinRxData2 = 5;

constexpr uint32_t kMeterPeriodMs = 250;      // 4 lines per second
constexpr uint32_t kStatusPeriodMs = 10000;   // status line every 10 s
constexpr uint32_t kSettleMs = 500;           // ignore start-up missed blocks
constexpr int kAudioMemoryBlocks = 8;         // input holds 2; tap releases

// Construction order matters: AudioStream updates objects in the order they
// are constructed, so the I2S2 input must come before the tap.
// Channel 0 = left slot = front mic; channel 1 = right slot = rear mic.
AudioInputI2S2 g_mics;
InputMeterTap g_meter;
AudioConnection g_patch_front(g_mics, cros::channelIndex(MicSlot::kFront),
                              g_meter, cros::channelIndex(MicSlot::kFront));
AudioConnection g_patch_rear(g_mics, cros::channelIndex(MicSlot::kRear),
                             g_meter, cros::channelIndex(MicSlot::kRear));

cros::PeriodicTimer g_meter_timer(kMeterPeriodMs);
cros::PeriodicTimer g_status_timer(kStatusPeriodMs);
uint32_t g_audio_start_ms = 0;
uint32_t g_missed_total = 0;
uint32_t g_last_updates = 0;
bool g_serial_was_open = false;

// True only when a host has the port open. Printing is skipped otherwise,
// so the sketch runs identically with the serial monitor disconnected.
bool serialOpen() { return static_cast<bool>(Serial); }

void printBanner() {
  Serial.println();
  Serial.println("=== Open CROS input bring-up ===");
  Serial.printf("target %s | git %s\n", CROS_TARGET_NAME, CROS_GIT_REV);
  Serial.printf(
      "board Teensy 4.1 | Teensyduino %d | platform teensy %s | "
      "framework-arduinoteensy %s | toolchain %s | gcc %s\n",
      TEENSYDUINO, CROS_PLATFORM_VERSION, CROS_FRAMEWORK_VERSION,
      CROS_TOOLCHAIN_VERSION, __VERSION__);
  Serial.printf("audio AudioInputI2S2 | %lu Hz | AUDIO_BLOCK_SAMPLES %d | "
                "AudioMemory %d\n",
                static_cast<unsigned long>(AUDIO_SAMPLE_RATE_EXACT + 0.5f),
                AUDIO_BLOCK_SAMPLES, kAudioMemoryBlocks);
  Serial.printf("pins BCLK %d | WS %d | DATA %d (100k pull-down to GND)\n",
                kPinBclk2, kPinLrclk2, kPinRxData2);
  Serial.println("slots front = left (SEL->GND) | rear = right (SEL->3.3V)");
  Serial.println("output headphone/codec NOT instantiated in this build");
#ifdef CROS_FIXTURE_BUILD
  Serial.println("note fixture target placeholder: output tests arrive in "
                 "Prompt 3; input meters only");
#endif
  Serial.printf("meter peak dBFS per %lu ms window; 'unfitted' = every "
                "sample in the window was exactly 0\n",
                static_cast<unsigned long>(kMeterPeriodMs));
  Serial.println();
}

void printStatus(uint32_t now_ms, uint32_t updates) {
  Serial.printf("# uptime %lu s | audio updates %lu | audio mem max %u/%d | "
                "missed blocks %lu\n",
                static_cast<unsigned long>(now_ms / 1000),
                static_cast<unsigned long>(updates),
                static_cast<unsigned>(AudioMemoryUsageMax()),
                kAudioMemoryBlocks,
                static_cast<unsigned long>(g_missed_total));
}

}  // namespace

namespace bringup {

void setup() {
  // Do not wait for the serial port: the sketch must run without a host.
  Serial.begin(115200);
  AudioMemory(kAudioMemoryBlocks);
  const uint32_t now = millis();
  g_audio_start_ms = now;
  g_meter_timer.start(now);
  g_status_timer.start(now);
  g_serial_was_open = serialOpen();
  if (g_serial_was_open) printBanner();
}

void loop() {
  const uint32_t now = millis();

  // Reprint the identity whenever a monitor attaches, since the boot banner
  // is lost if no host was listening at power-up.
  const bool open = serialOpen();
  if (open && !g_serial_was_open) printBanner();
  g_serial_was_open = open;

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
  const bool stalled = updates == g_last_updates;
  g_last_updates = updates;

  if (!open) return;

  char line[128];
  cros::formatMeterLine(line, sizeof(line), front, rear, g_missed_total);
  Serial.print(line);
  if (stalled) Serial.print(" | AUDIO STALLED");
  Serial.println();

  if (g_status_timer.due(now)) printStatus(now, updates);
}

}  // namespace bringup
