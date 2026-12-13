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
| `src/shared/` | Thin Teensy-side code shared by both firmware targets: the app loop, Audio library adapters, codec, watchdog and calibration storage |
| `src/normal/` | `normal` env: the wearable firmware |
| `src/fixture/` | `fixture` env: bench-only firmware. Adds the calibration-writing commands; the output tests arrive in Prompt 3. |
| `src/i2sprobe/` | `i2sprobe` env: raw 32-bit I²S2 word dump for checking mic timing on a new cable |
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

## Prompt 2: fixed-gain route and mute controls

Both targets run the Phase 1 route:

```text
front mic (I2S2 left) -> DC block 20 Hz -> slider gain (ramped) -> peak limiter
  -> hard clip at the ceiling -> SGTL5000 headphone RIGHT (left plays silence)
```

- **Mics:** `AudioInputI2S2` at 44.1 kHz with 128-sample blocks. BCLK is pin
  4, WS pin 3, shared data pin 5 with a pull-down to GND. Front is the left
  slot (SEL to GND), rear the right slot (SEL to 3.3 V). The clock pins use a
  soft pad drive (2/7, slow) because full drive rings on breadboard jumpers
  and upsets the right-slot mic.
- **DC block:** the SPH0645 mics carry a DC offset near −25 dBFS, so a
  first-order 20 Hz high-pass runs before any gain. This is an addition to
  the plan's baseline, which only had an optional low cut in Prompt 7.
- **Gain:** set only by the slider, in 2 dB steps from 0 dB up to the
  calibration's maximum (never above 40 dB). Increases ramp at 40 dB/s from
  −60 dB; decreases and mute land within one audio block.
- **Limiter and clip:** zero-lookahead sample-peak limiter (instant attack,
  100 ms release), then a hard clip in the integer domain at the same
  ceiling, so no output sample can exceed it. The ceiling comes from the
  calibration and may not be set above −1 dBFS.
- **Codec:** headphone gain fixed at −6 dB, DAC to headphones (analog bypass
  off), line out muted. The headphone output is forced muted as the very
  first step of boot, because a watchdog reset does not reset the SGTL5000.

All constants live in [`lib/cros_core/src/cros/limits.h`](lib/cros_core/src/cros/limits.h).

### The slider is the only control

Wiring is in [docs/wiring W4](docs/wiring/README.md#w4-slider): 3.3 V →
1 kΩ → 10 kΩ linear pot → GND, wiper to pin 24 (A10) with a 1 MΩ pull-down.

| Reading | Meaning |
| --- | --- |
| bottom of travel (below ~0.1 V) | mute |
| above ~0.2 V | gain steps, top step near 2.95 V |
| open wiper or open top leg | reads 0 V: mute |
| open ground leg (above ~3.18 V) | fault: mute, and re-arm needed |

The output unmutes only by **deliberate enable**: the slider must rest at
the bottom for 200 ms (that arms it) and then be raised. Boot, a watchdog
reset, a serial mute, a slider fault, a codec fault and an audio stall all
leave it muted until that happens, so a slider left up at power-up never
unmutes. Pulling the slider down mutes; raising it again unmutes.

### Calibration

The output stays muted until the EEPROM holds a valid fixture-derived
calibration: a versioned, CRC-checked record with the limiter ceiling, the
maximum gain, the codec gain it was measured at and a label. The normal
target only reads it. Only the fixture target can write it:

```text
cal show
cal set -12.0 30 EarPodA 1k+10R 2027-01
cal clear
```

A record measured at a different codec gain, or with any field out of
range, is rejected. Changes take effect at the next boot. Don't write a
calibration until the W6 measurements on EARS give you the numbers.

### Watchdog and stalls

The RTWDOG (250 ms) is fed only when both `loop()` and the audio update
have made progress. If the audio update stops, `loop()` mutes the codec
within 20 ms, then the watchdog resets the board, which boots muted.

### Serial interface

Type a command and press Enter. Serial can mute, but it can never unmute or
change gain.

| Command | Action |
| --- | --- |
| `m` / `mute` | mute and disarm; pull the slider down, then raise it, to unmute |
| `s` / `status` | print the control status line now |
| `h` / `help` | list commands |
| `cal ...` | fixture target only, see above |

Once a second it prints a control status line:

```text
ctl ACTIVE step 3/16 +4.0 dB now +4.0 dB | out ON (playing) | slider 941/938 | cal OK ceil -12.0 dBFS max +30.0 dB | codec OK hp on | lim -0.0 dB | out pk -31.2 dBFS clip 0
```

- `ctl`: control state (`DISARMED`, `ARMED`, `ACTIVE`, `FAULT`), the gain
  step and its target gain, and the current ramped gain.
- `out`: `ON`, or `MUTED` with the reason.
- `slider`: raw and filtered 12-bit readings.
- `lim`: deepest limiter gain reduction in the last second. `out pk`: the
  output peak. `clip`: samples the hard clip had to change (should be 0).

### Input meters

At boot, and again whenever a serial monitor attaches, it prints a banner
with the target, git revision, package versions, codec, calibration and
watchdog state. Four meter lines per second show the raw mic inputs,
before the DC block:

```text
front       -42.3 dBFS | rear unfitted         | missed 0
front       -42.3 dBFS | rear       -28.7 dBFS | missed 0
front    0.0 dBFS CLIP | rear       -28.7 dBFS | missed 2
```

Every 10 s it also prints a `#` health line with the uptime, audio update
count, peak audio memory, missed blocks and peak audio CPU.

- **Level** is the largest absolute 16-bit sample in a 250 ms window, in
  dBFS. It includes the mic's DC offset, so an SPH0645 in a quiet room reads
  about −25 dBFS. `CLIP` means the window reached the 16-bit rails.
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

### Prompt 1 first bench check (before EARS arrives)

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

### Prompt 2 bench checks (before EARS arrives)

Host tests cover the DSP, the slider logic, the calibration record and the
watchdog gate. These behaviours still need observing on the bench, with the
EarPods **off-ear** and the attenuated W3 lead fitted:

1. Boot with no calibration: the banner says the output stays muted, the
   status line shows `out MUTED (no valid calibration)`, and moving the
   slider changes `step` without unmuting.
2. Boot with the slider up: `DISARMED`, and it stays muted until the slider
   rests at the bottom and is raised.
3. Slider fault: lift the slider's ground lead. Expect `FAULT`, then
   `DISARMED` when it is reconnected.
4. Codec missing: boot without the adaptor's I²C jumpers. Expect
   `codec NOT FOUND` and `out MUTED (codec fault)`.
5. With a calibration written by the fixture: listen at the off-ear EarPod
   for a fade-in on unmute, prompt mute on slider-down and serial `m`, and
   no click or pop at boot, at reflash or at unplug.
6. Watchdog: a forced hang (Prompt 6) must reset the board within about
   250 ms and come back muted. Check that the banner reports
   `last reset WATCHDOG` afterwards. The RTWDOG clock rate is nominal until
   this is measured.
