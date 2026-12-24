# Open CROS

Open-source CROS (*contralateral routing of signal*) glasses. Microphones on
the left temple pick up a talker on the deaf side, and the sound plays at the
right ear while that ear stays open to the room. The current build is a
Phase 1 bench rig: a Teensy 4.1 with a Rev D audio adaptor, two I²S MEMS mics
and an attenuated right EarPod.

- [PLAN.md](PLAN.md): the plan, the coding prompts and the wiring diagrams
- [PROGRESS.md](PROGRESS.md): what's done, bench results and deviations from the plan
- [docs/toolchain.md](docs/toolchain.md): pinned toolchain versions
- [smart-glasses-cros/](smart-glasses-cros/README.md): companion project that
  runs the same route on existing smart glasses

## Layout

| Path | Contents |
| --- | --- |
| `lib/cros_core/` | Hardware-independent DSP and control code. Plain C++17 with no Arduino headers, compiled by both the Teensy and native builds. |
| `src/shared/` | Thin Teensy-side code shared by both firmware targets: the app loop, Audio library adapters, codec, watchdog and calibration storage |
| `src/normal/` | `normal` env: the wearable firmware |
| `src/fixture/` | `fixture` env: bench-only firmware. Adds the calibration-writing commands. |
| `src/i2sprobe/` | `i2sprobe` env: raw 32-bit I²S2 word dump for checking mic timing on a new cable |
| `test/` | Unity host tests, run in the `native` env |
| `scripts/build_identity.py` | Stamps the git revision and resolved package versions into the firmware |
| `docs/wiring/` | Wiring diagram SVGs and the script that generates them |

## Build and test (no hardware needed)

```sh
brew install platformio  # or: python3 -m pip install platformio
pio pkg install          # installs the pinned platform and packages
pio test -e native       # host tests (never flashes the board)
pio run                  # compile normal + fixture for Teensy 4.1
pio run -e normal        # compile one target
pio run -t clean         # clean before comparing block-size builds
```

The audio block size comes from `audio_block_flags` in `platformio.ini`, so
the core, the Audio library and the sketch always build with the same value.

## Flashing and the serial monitor (bench actions)

These are deliberate operator steps. No tool or script flashes the board or
plays a signal automatically. Wire the rig first, following
[PLAN.md](PLAN.md#phase-1--prove-a-single-route-on-the-bench), and keep the
EarPods off-ear during bench work.

```sh
pio device list                      # find the Teensy port, e.g. /dev/cu.usbmodem123456701
pio run -e normal -t upload          # build and flash the normal target
pio run -e fixture -t upload         # or the bench-only fixture target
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

The sketch never waits for the serial port, so it runs the same with the
monitor disconnected. You can open the monitor at any time and the banner
will print.

## Using the firmware

### Slider

The slider is the only control. Wiring is in
[PLAN.md, W4](PLAN.md#25-route-the-front-mic-with-mute-and-watchdog): 3.3 V →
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
unmutes. Pulling the slider down mutes. Preview also requires a fresh
serial command for each run.

### Live bench preview

Keep the EarPod on the bench, away from ears. Use the verified W3 attenuator.
The digital limit cannot establish sound pressure or bound analog transients.
The optional `preview` target ignores EEPROM and has no calibration commands.
It sends the front mic to the right channel only. The preview adds
8 dB of mic gain after DC removal and before limiting. The slider and
`now` readings show attenuation relative to the limited signal. Above mute, the slider
selects 19 levels from −36 to 0 dB in 2 dB steps after the limiter so loud
inputs still respond to the slider. The limiter and final hard clip stay
at −39 dBFS. Quiet inputs and background noise can be louder at every step.

The ramp starts at −60 dB and rises at 12 dB/s (five seconds to maximum).
Once the filtered slider changes steps, the DSP reaches a lower target
within one 128-sample block (about 2.9 ms). Slider filtering and output
buffering add delay. Watch the requested step and the current level
(`now`) in the serial monitor. The limiter reads the mic even while muted.

1. Disconnect the headphone plug, lower the slider and exit the monitor with
   Ctrl-C. Run `pio run -e preview -t upload`, then `pio device monitor -e preview`.
2. Check for `target preview`, `PREVIEW locked`, `ARMED`, `out MUTED` and
   `codec OK hp muted`. Connect the attenuated lead with the EarPod on the bench.
3. Enter `preview start`, then raise the slider. Speak near the front mic.
   Look for `PREVIEW enabled`, `out ON`, `hp on` and a changing `out pk`.
   The digital peak is useful even if the EarPod is too quiet to hear.
4. Lower the slider or enter `m` to stop. Check for `PREVIEW locked` and
   `out MUTED`. A detected monitor disconnect, fault or 30 seconds from
   the command also ends the run. The slider can still show `ACTIVE` while
   locked. Return to the bottom and repeat the command for each run.
5. To restore normal firmware, mute, disconnect the headphone plug, exit the
   monitor and run `pio run -e normal -t upload`.

### Calibration

On normal and fixture builds, output stays muted until the EEPROM holds a valid fixture-derived
calibration. The normal target only reads it. Only the fixture target can
write it:

```text
cal show
cal set -12.0 30 EarPodA 1k+10R 2027-01
cal clear
```

`cal set <ceiling_dbfs> <max_gain_db> <label>`: the label is the rest of the
line (earpiece, attenuator, date). The record also stores the codec gain it
was written at, and a record from a different codec gain is rejected.
Changes take effect at the next boot. Don't write a calibration until the
[EARS output measurements](PLAN.md#31-output-ceilings) give you the numbers.

### Serial commands

Type a command and press Enter. Serial can mute, but it can never unmute or
change gain.

| Command | Action |
| --- | --- |
| `m` / `mute` | mute and disarm; pull the slider down, then raise it, to unmute |
| `s` / `status` | print the control status line now |
| `h` / `help` | list commands |
| `preview start` | preview only, authorize one run with the slider down |
| `cal ...` | fixture target only, see above |

### Reading the serial output

At boot, and again whenever a serial monitor attaches, it prints a banner
with the target, git revision, package versions, codec, calibration and
watchdog state.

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

Four meter lines per second show the raw mic inputs, before the DC block:

```text
front       -42.3 dBFS | rear unfitted         | missed 0
front       -42.3 dBFS | rear       -28.7 dBFS | missed 0
front    0.0 dBFS CLIP | rear       -28.7 dBFS | missed 2
```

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

Every 10 s it also prints a `#` health line with the uptime, audio update
count, peak audio memory, missed blocks and peak audio CPU.

## Bench checks without an acoustic fixture

Keep the headphone plug disconnected. With the normal build running, close
the serial monitor and use Python 3 with pyserial. Replace the example port
with the Teensy port from `pio device list`. The first command records a new
65-second text log. The second checks that same log offline.

```sh
python3 scripts/muted_check.py bench.log --port /dev/cu.usbmodem220312401
python3 scripts/muted_check.py bench.log
python3 -m unittest discover -s scripts
```

Use the same `--seconds` value on both commands for a longer check. Logs
contain level readings and device status, without audio samples. The check
expects both meter channels, zero reported missed blocks since boot,
advancing health counters, muted status and a single reset banner.
Serial gaps can reflect host delays. The CPU and memory peaks are since boot.
This check cannot detect repeated audio samples, measure sound pressure or
verify physical mute, latency or the full one-hour output test.
