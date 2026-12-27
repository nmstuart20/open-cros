# The kit's program

Five microphones in, B8 in the middle, sound out, on the Alif DK-E8. Written on December 25,
2026, before the kit arrived. **It has never run on the kit, and nothing may be worn**
([docs/safety.md](../../docs/safety.md)).

| Path | Contents |
| --- | --- |
| `../crates/cros-kit/` | Everything about the sound: levels, algorithm, limiter, mute. Rust, and the same on every computer |
| `src/main.c` | The sound thread, the button, the watchdog and a report every second |
| `src/audio.c`, `codec.c` | Microphones, speaker and headphone chip |
| `src/unit.c` | B8's network on the neural unit Ethos-U55, without TensorFlow |
| `boards/` | Pins and settings, for the kit and for the emulator |
| `Containerfile`, `west.yml` | Compiler, Zephyr and drivers, in fixed versions |
| `check_rust.sh` | Stops the build if the compiler makes a mistake that we ran into |

## Build and test

From `open_cros_lab`, with Podman running. Versions with B6 or B8 need its weights, and B8 on the
kit also needs the files from `npu.py` ([README](../README.md#for-the-neural-units)). Images that
contain weights stay out of git.

```sh
podman build --network=host -t open-cros-lab-kit firmware    # once
firmware/test.sh                                             # all that can be tested without the kit
firmware/build.sh kit b8                                     # target/kit/kit-b8/zephyr/
```

`test.sh` plays three seconds through each version on an emulated Cortex-M55, and compares every
sample with this computer. On December 25 they were identical, for `through`, `b6` and `b8`. In
the emulator, B8's network runs on the main processor, because QEMU has no neural unit.

## How it behaves

- It starts silent. Pressing the joystick turns the sound on, and pressing it again turns it off.
- It goes silent, and stays so until the next press, if a block is lost or late, the neural unit
  fails or is late, a number isn't finite, or the headphone chip doesn't answer.
- After a crash, or half a second without sound, it restarts, silent.
- The limiter and hard limit come last, at 85 dB SPL. That is only as right as `LOUDEST_PA`, which
  is **assumed**.
- There are no test tones, and no way around the limiter.

Every second it reports: the longest time to play a block, the longest work in each of four blocks,
how early the last sound came, the level at each microphone, and counts of faults. The console is
UART4 (switch SW4).

## Wiring

| Microphones | Data | Clock |
| --- | --- | --- |
| Right front (L/R pin to ground), right rear (L/R high) | P0_4 | P0_5 |
| Left front (ground), left rear (high) | P0_6 | P0_5 |
| Center (ground) | P5_1 | P0_5 |
| The two on the board, used by `through` and `b6` | P5_4 | P6_7 |

- **Check on the schematic first** where these pins come out, and at which voltage. The chip's side
  is 1.8 V, but the Click connector's voltage is set by jumper JP7, to 3.3 V in the guide's picture.
- P5_1 also belongs to the SD card. Leave the slot empty.
- One clock pin for all three pairs is assumed to work, because one block of the chip makes them.
- Which L/R level comes first in a pair is assumed too. Tap each microphone, and watch the report.

## When the kit arrives

1. Build `through` and load it. Loading hasn't been tried: Alif's SETOOLS or the kit's J-Link.
2. Connect the headphone jack to a line input or a measuring device. No earphone in an ear.
3. **Lost, late, failed** must stay at 0. Then add `-DCONFIG_KIT_FIVE_MICS=y`.
4. **Timing between microphones:** add `-DCONFIG_KIT_RECORD=y` as well. It keeps the last 26
   seconds of all five in SRAM1, for the debugger to save. Clap, and compare when it arrives.
5. **Levels:** set `MIC_FULL_SCALE_PA` and `MIC_CORRECTION_DB` from a known sound, and
   `LOUDEST_PA` from a measurement at the ear.
6. `b6`, then `b8`. B8 first runs one step with a known answer on the neural unit, and prints its
   time and the largest difference, which should be 0.
7. One hour without a fault, then delay and power.

## Not known until then

- **Everything in `audio.c`, `codec.c` and `unit.c`.** It compiles against the real drivers, but none
  of it has run. The headphone chip's setup is the most likely to need work.
- **Whether B8 is fast enough** ([SPEC §6.6](../SPEC.md#66-the-program-on-the-kit)).
- **The microphones' filter.** Alif's examples use a different one for each channel, which would
  upset B8. This program switches them off. The response that is left has to be measured.
- **A pulled cable** doesn't mute it yet. That needs to know how quiet a working microphone gets.
  It must be there before the first wear.
