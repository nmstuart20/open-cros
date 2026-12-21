# Progress

What has been done against [PLAN.md](PLAN.md), newest state first. Update this file when a prompt lands, a bench check is run or the hardware changes.

## Current state (2026-12-21)

**Phase 1, bench.** Prompts 1 and 2 are implemented and host-tested. The Prompt 1 bench check passed on the SPH0645 mics. The W3 resistance checks and initial W4 slider and mute checks passed. Acoustic calibration remains pending. In the meantime the software for Prompts 3–6 and 9 can be written and host-tested.

**Hardware.** The miniDSP EARS purchase is deferred. Continue with the headphone plug disconnected. Next, verify slider fault detection and recovery, then check microphone placement and repeatability. Acoustic testing remains pending access to a calibrated fixture.

## Phase 1 prompts

| Prompt | Status | Commit |
| --- | --- | --- |
| 1. Project setup and input-only firmware | Done; bench check passed | `e673c28`, `e7a04e6`, `ea056a8` |
| 2. Fixed-gain route and mute controls | Host tests pass, initial bench checks passed, remaining checks pending | `5f2ae24` |
| 3. Fixture-only output test | Not started | |
| 4. EARS captures to output measurements | Not started | |
| 5. Delay, response, hiss and mic matching | Not started | |
| 6. Faults and one-hour soak | Short muted serial check passed, full test pending | |
| 7. Tuning options and bench report | Not started | |
| 8. Optional DSP experiment | Not started | |
| 9. Digits-in-noise self-test | Not started | |

Supporting work: the plan switched from a button to a slide pot for gain and mute (`438c173`); wiring diagrams added (`d3564ce`) and redrawn for the SPH0645 pin order (`22bc4e3`). Pinned toolchain versions are in [docs/toolchain.md](docs/toolchain.md).

## Phase 1 gates

| Check | Status |
| --- | --- |
| Passive cap ≤90 dB SPL peak | Pending (needs EARS, Prompts 3–4) |
| Firmware limiter ≤85 dB SPL peak | Pending (needs EARS, Prompts 3–4) |
| Mic-to-ear latency ≤3 ms (fallback ≤5 ms) | Pending (Prompts 5, 7) |
| Response and hiss documented | Pending (Prompt 5) |
| Faults recover muted | Pending (Prompt 6) |
| One hour with zero dropouts | Pending (Prompt 6) |
| Self-fit and right-ear DIN baseline | Pending (Prompt 9, after the output ceilings pass) |

## Bench log

### Prompt 1 bring-up (2026-12-12)

- The bench mics are Adafruit **SPH0645LM4H** breakouts, the drop-in replacement for the discontinued ICS-43434 the plan was written for. The silkscreen order is 3V, GND, BCLK, DOUT, LRCL, SEL; the wiring diagrams were redrawn to match.
- Each mic carries a DC offset of about −1700 to −1850 LSB (16-bit), which reads about −25 dBFS peak in a quiet room.
- With the Teensy's default fast clock pad drive, the right-slot (SEL high) mic lost bit-count lock on breadboard jumpers; the left-slot mic did not. Fixed by a soft pad drive (2/7, slow) on pins 3 and 4. No bit shift is needed in either slot. If right-slot garbage returns on a new cable, suspect clock edges first, then run the `i2sprobe` env.
- Front and rear channels identified and labelled.

### Muted input stability (2026-12-21)

The [65-second serial log](docs/bench/2026-12-21-muted.log) from normal build `e8cb67707f52` passed [the read-only check](scripts/muted_check.py). Both mic channels reported throughout. The device reported zero missed blocks, peak CPU 0.9% and peak audio memory 4/12. The controller stayed disarmed with blank calibration. All 68 native tests passed. The serial checker also passed synthetic clean and damaged log tests.

Replay with `python3 scripts/muted_check.py docs/bench/2026-12-21-muted.log`. This short run leaves the one-hour output and acoustic checks pending.

### Prompt 2 bench checks

On 2026-12-21 the builder reported matching W3 resistor readings. The Teensy 4.1 ran the normal build at `e8cb67707f52`. The SGTL5000 reported OK and both microphone meters reported zero missed updates during the check.

- A10 filtered readings were about 30 at minimum, 1,890 at midpoint and 3,690 at maximum.
- The controller started DISARMED at high travel, became ARMED at minimum, then ACTIVE when raised. With calibration blank, the output remained MUTED and the codec reported headphones muted.
- Serial `m` at maximum returned the controller to DISARMED. No calibration was written. Acoustic output, calibrated gain and fault recovery remain unverified.

The checklist is in [PLAN.md](PLAN.md#prompt-2-implement-the-fixed-gain-route-and-mute-controls).

## As built: Prompt 2 firmware

Both targets run the Phase 1 route:

```text
front mic (I2S2 left) -> DC block 20 Hz -> slider gain (ramped) -> peak limiter
  -> hard clip at the ceiling -> SGTL5000 headphone RIGHT (left plays silence)
```

- **Mics:** `AudioInputI2S2` at 44.1 kHz with 128-sample blocks. BCLK is pin 4, WS pin 3, shared data pin 5 with a pull-down to GND. Front is the left slot (SEL to GND), rear the right slot (SEL to 3.3 V). The clock pins use the soft pad drive described above.
- **Gain:** set only by the slider, in 2 dB steps from 0 dB up to the calibration's maximum (never above 40 dB). Increases ramp at 40 dB/s from −60 dB; decreases and mute land within one audio block.
- **Limiter and clip:** zero-lookahead sample-peak limiter (instant attack, 100 ms release), then a hard clip in the integer domain at the same ceiling, so no output sample can exceed it. The ceiling comes from the calibration and may not be set above −1 dBFS.
- **Codec:** headphone gain fixed at −6 dB, DAC to headphones (analog bypass off), line out muted. The headphone output is forced muted as the very first step of boot, because a watchdog reset does not reset the SGTL5000.
- **Calibration:** a versioned, CRC-checked EEPROM record with the limiter ceiling, the maximum gain, the codec gain it was measured at and a label. Only the fixture target can write it. A record measured at a different codec gain, or with any field out of range, is rejected. Output stays muted without a valid one.
- **Watchdog:** RTWDOG at 250 ms, fed only when both `loop()` and the audio update have made progress. If the audio update stops, `loop()` mutes the codec within 20 ms, then the watchdog resets the board, which boots muted. The RTWDOG clock rate is nominal until measured.

All constants live in [`lib/cros_core/src/cros/limits.h`](lib/cros_core/src/cros/limits.h).

## Deviations from the plan

- **SPH0645LM4H mics instead of ICS-43434** (discontinued). Pin order differs; wire by the printed names.
- **DC block before gain.** The SPH0645 DC offset (near −25 dBFS) needs a first-order 20 Hz high-pass ahead of any gain. The plan's baseline only had an optional low cut in Prompt 7.
- **Soft I²S2 clock pad drive** on pins 3 and 4, for the right-slot lock problem above.
- **`i2sprobe` env** added: a raw 32-bit I²S2 word dump for checking mic timing on a new cable.

## Companion track: stock smart glasses

- Brilliant Labs Halo ordered at $399 in December 2026. Delivery date unknown; Discord buyers report waits of months.
- Asked on Raven's Discord (December 2026) whether Prism exposes each microphone individually. No answer yet; Prism is deferred until it does.
- Not started on hardware. Prep that doesn't need the glasses: the Zephyr west workspace, a build of tag `0.8.33`, and the bench fixtures. See the [prototype plan](smart-glasses-cros/prototype-plan.md).
