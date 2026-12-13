# Toolchain record

PlatformIO resolved these versions on 2026-12-04 for Prompt 1. They are
pinned in `platformio.ini` and printed in the firmware boot banner. Update
this file whenever a pin changes.

| Item | Version | Notes |
| --- | --- | --- |
| PlatformIO Core | 6.2.0 | Homebrew `platformio` |
| Platform `platformio/teensy` | 6.1.0 | `platform = teensy@6.1.0` |
| `framework-arduinoteensy` | 1.162.0 | Teensyduino 1.62. Contains the Teensy 4 core and bundled libraries. Pinned exactly through `platform_packages`. |
| Teensy Audio library | 1.3 | Bundled in the framework above (`libraries/Audio/library.properties`) |
| `toolchain-gccarmnoneeabi-teensy` | 1.150201.0 | GCC 15.2.1, pinned exactly |
| `tool-teensy` | 1.162.0 | Provides `teensy_loader_cli` and `teensy_reboot` for `upload_protocol = teensy-cli` |
| Platform `native` | 1.2.1 | Host tests, using Apple clang 21 |
| Unity | 2.6.1 | Host test framework |

## Is the bundled Teensyduino recent enough?

Yes. Teensyduino 1.62 provides everything Prompts 1–9 currently need, so
there's no need to switch to arduino-cli:

- `AudioInputI2S2`. Pin mux confirmed in `input_i2s2.cpp`: data on pin 5,
  BCLK on pin 4 and WS on pin 3 through `AudioOutputI2S2::config_i2s()`.
- The core's `AudioStream.h` guards `AUDIO_BLOCK_SAMPLES` with `#ifndef`, so
  the build flag overrides it. A clean verbose build of `normal` showed
  `-DAUDIO_BLOCK_SAMPLES=128` on all 233 compile commands, covering the core,
  the Audio library, `cros_core` and the sketch.
- The `USB_MIDI_AUDIO_SERIAL` USB type for the Prompt 5 diagnostic mode.

Things to watch:

- No watchdog library is bundled. Prompt 2 programs the i.MX RT1062
  RTWDOG registers directly (`src/shared/watchdog.cpp`).
- The USB audio code buffers in whole `AUDIO_BLOCK_SAMPLES` blocks. Check the
  Prompt 5 diagnostic at 128 samples first. Treat small-block USB audio as
  unverified until it's tested.

## Reproducing the toolchain

```sh
brew install platformio          # or: python3 -m pip install platformio
pio pkg install                  # installs the pinned platform and packages
```
