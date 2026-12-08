# Open CROS

Open-source CROS glasses. See [initial_build_plan.md](initial_build_plan.md)
for the plan and [phase_1_coding_prompts.md](phase_1_coding_prompts.md) for
the Phase 1 coding tasks. Pinned toolchain versions are in
[docs/toolchain.md](docs/toolchain.md).

For the route that programs an existing pair of glasses, see the
[smart-glasses CROS companion project](smart-glasses-cros/README.md). It
compares Halo, Prism and other frames and gives the bench tests for choosing one.

## Layout

| Path | Contents |
| --- | --- |
| `lib/cros_core/` | Hardware-independent DSP and control code. Plain C++17 with no Arduino headers, compiled by both the Teensy and native builds. |
| `src/shared/` | Thin Teensy-side code shared by both firmware targets, such as the Audio library adapter and the bring-up sketch |
| `src/normal/` | `normal` env: the wearable firmware |
| `src/fixture/` | `fixture` env: bench-only firmware. Placeholder until Prompt 3. |
| `test/` | Unity host tests, run in the `native` env |
| `scripts/build_identity.py` | Stamps the git revision and resolved package versions into the firmware |

## Build and test (no hardware needed)

```sh
pio test -e native       # host tests (never flashes the board)
pio run                  # compile normal + fixture for Teensy 4.1
pio run -e normal        # compile one target
pio run -t clean         # clean before comparing block-size builds
```

The audio block size comes from `audio_block_flags` in `platformio.ini`, so
the core, the Audio library and the sketch always build with the same value.

## Flashing and the serial monitor (bench actions)

These are deliberate operator steps. No tool or script flashes the board or
plays a signal automatically.

```sh
pio device list                      # find the Teensy port, e.g. /dev/cu.usbmodem123456701
pio run -e normal -t upload          # build and flash the normal target
pio device monitor                   # open USB serial (Ctrl-C to exit)
pio device monitor -p /dev/cu.usbmodem123456701   # override the port if needed
```

On a new Teensy, or after a crash, the upload may stop at "Waiting for Teensy
device...". Press the white program button on the Teensy once. USB serial
ignores the baud rate. `monitor_speed = 115200` is only there so the monitor
has a value.

`platformio.ini` limits the monitor to `/dev/cu.usbmodem*`, which is how a
Teensy appears on macOS. This stops it from connecting to a paired Bluetooth
headset's serial port. If no Teensy is connected, the monitor lists the
available ports and asks you to choose. Press Ctrl-C instead.

## Prompt 1: input-only bring-up

The `normal` and `fixture` targets currently run the same input-only
sketch:

- `AudioInputI2S2` at 44.1 kHz with 128-sample blocks. BCLK is pin 4, WS is
  pin 3 and shared data is pin 5, with a 100 kΩ pull-down to GND.
- Front mic is the left slot (SEL to GND) on channel 0. Rear mic is the right
  slot (SEL to 3.3 V) on channel 1.
- The headphone output, the SGTL5000 codec and the I²S1 output are **not
  instantiated**.

At boot, and again whenever a serial monitor attaches, it prints a banner
with the target, git revision, Teensyduino and package versions, sample rate
and `AUDIO_BLOCK_SAMPLES`. After that it prints four meter lines per second:

```text
front       -42.3 dBFS | rear unfitted         | missed 0
front       -42.3 dBFS | rear       -28.7 dBFS | missed 0
front    0.0 dBFS CLIP | rear       -28.7 dBFS | missed 2
```

Every 10 s it also prints a `#` status line with the uptime, audio update
count, peak audio memory and missed blocks.

- **Level** is the largest absolute 16-bit sample in a 250 ms window, in
  dBFS. One LSB reads −90.3 dBFS. A fitted mic in a quiet room should sit a
  little above that, never at "unfitted". `CLIP` means the window reached
  the 16-bit rails.
- **unfitted** means every sample in the window was exactly zero. That is
  what an empty slot reads with the pull-down holding the data line low. If
  an empty slot shows a level instead, check the 100 kΩ pull-down, the SEL
  strap and the wiring before suspecting the firmware.
- **no data** means no audio blocks arrived. With `AUDIO STALLED` appended,
  the audio update has stopped running.
- **missed** counts audio updates since boot that delivered no block,
  ignoring the first 500 ms of start-up. It should stay at 0.

The sketch never waits for the serial port, so it runs the same with the
monitor disconnected. You can open the monitor at any time and the banner
will print.

### First bench check (before EARS arrives)

Leave the EarPods disconnected. Follow the build plan, Phase 1 §2 step 2:

1. With USB unplugged, wire the front mic only, with SEL to GND and the
   pull-down fitted. Plug in, flash and open the monitor. Expect a front
   level and `rear unfitted`.
2. Make a sound close to the front port. The front level should rise.
3. Unplug, then add the rear mic with SEL to 3.3 V. Plug back in.
4. Excite each port at close range. The matching channel should respond more
   strongly. Label the leads **front** and **rear**.
5. If the empty slot is noisy with one mic fitted, check the pull-down.

Record the banner, a few meter lines from each step, and the observed result.
