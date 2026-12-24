# Progress

> **Archived December 24, 2026.** This is the log of the Teensy bench rig, which is paused. Current status: [PROGRESS.md](../../PROGRESS.md).

What has been done against [PLAN.md](PLAN.md), newest state first. Update this file when a prompt lands, a bench check is run or the hardware changes.

## Current state (2026-12-23)

**Phase 1, bench.** Prompts 1 and 2 are implemented and host-tested. The Prompt 1 bench check passed on the SPH0645 mics. The W3 resistance checks and initial W4 slider and mute checks passed. Acoustic calibration remains pending. In the meantime the software for Prompts 3–6 and 9 can be written and host-tested.

**Hardware.** The miniDSP EARS purchase is deferred. The slider fault and recovery check passed. The builder heard the right EarPod play a melody after the DAC routing fix. The bench lead now uses 100 Ω series and 10 Ω shunt. The original W3 checks used 1 kΩ series. The corrected live speech preview ran through slider-down mute. Acoustic calibration and output ceilings remain pending.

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

Supporting work: the plan switched from a button to a slide pot for gain and mute (`438c173`); wiring diagrams added (`d3564ce`) and redrawn for the SPH0645 pin order (`22bc4e3`). Pinned toolchain versions are in [docs/toolchain.md](../toolchain.md).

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

### Preview gain and ceiling adjustment (2026-12-23)

The builder preferred the +8 dB mic gain and −39 dBFS digital ceiling
for the off-ear podcast test, describing playback as louder and clearer
than the +6 dB run. Use this setting as the baseline for bench comparisons.
All 77 host tests passed, including the new headroom check and full-scale
peak bound of 367 counts. Normal, fixture and preview built. The Teensy
reported the new preview settings and muted headphones after upload.
The [off-ear +8 dB podcast run](../bench/2026-12-23-podcast-plus8.log)
reached −39 dBFS in 12 of 17 full-gain readings. The final clip stage
clamped 232 samples. No missed blocks were reported. The timeout muted
the codec with the slider raised. Acoustic levels remain unmeasured.

### Preview microphone gain (2026-12-23)

The previous preview doubled the front mic signal (+6 dB) before limiting.
The 19 slider steps, −40 dBFS ceiling and −6 dB codec setting are unchanged.
All 76 host tests passed, including a quiet input check at every step.
All three targets built. The flashed preview reported +6.0 dB mic gain,
locked preview and muted headphones.

The [off-ear podcast run with +6 dB](../bench/2026-12-23-podcast-plus6.log)
at step 19/19 peaked at −42.8 dBFS, compared with −48.9 dBFS previously.
No limiter reduction, hard clips or missed blocks were reported during
playback. The timer muted the codec with the slider still raised.

### Full-slider melody and podcast comparison (2026-12-23)

The [melody](../bench/2026-12-23-joy-after-probe.log) peaked at −41.3 dBFS.
After restoring preview, the [podcast repeat](../bench/2026-12-23-podcast-repeat.log)
peaked at −48.9 dBFS. Both used step 19/19. The limiter reported no
gain reduction during active podcast playback and no samples clipped.
The timeout muted the codec with the slider still raised. The builder
confirmed hearing both the melody and podcast before the gain increase.

### Microphone check after melody retry (2026-12-23)

The [close test](../bench/2026-12-23-tone-close.log) used the same
two-tone diagnostic as December 22. Each mic captured 256 blocks in each
of ten windows. Both bursts of each tone were detected. At 1033.6 and
1722.7 Hz, median tone levels above silent baselines were 18.9 and 34.2 dB
on the rear mic, and 21.2 and 37.9 dB on the front mic. These are relative
measurements of the tones, not SPL or a recording of the earlier melody.

In the [distance control](../bench/2026-12-23-tone-away.log), both mics
again captured all ten windows. With the EarPod away, rear-mic levels
relative to the silent baseline were +0.5 and −5.4 dB. Neither tone
consistently rose above background. This supports acoustic output during
the close test. The 19-step mic preview was restored and verified muted.

### Melody with volume control (2026-12-23)

The [right-channel melody](../bench/2026-12-23-joy.log) played at step
12/19 (−14 dB) and peaked at −55.3 dBFS without digital clipping, 14 dB
below the previous audible run. The builder could not hear the melody
at this setting. The mic preview was restored and verified muted.

The [full-slider repeat](../bench/2026-12-23-joy-full.log) reached
19/19 and −41.3 dBFS with zero clips, matching the digital peak of the
audible December 22 run. The builder could not hear this repeat.
After an interrupted restore, a serial check showed the melody target
still installed, disarmed and muted. Acoustic output was not measured.

After the builder reported a possible loose wire, the [retry](../bench/2026-12-23-joy-retry.log)
again reached 19/19 and −41.3 dBFS with zero digital clips or reported
missed blocks. The melody firmware ended disarmed with the codec muted.

### Podcast comparison (2026-12-23)

The [off-ear run](../bench/2026-12-23-podcast.log) showed about 10 seconds
of active output. The slider reached step 14/19 (−10 dB) and the digital
output peaked at −50 dBFS with no hard clips or missed blocks reported.
The timer muted the codec with the slider still raised. The log alone
cannot establish whether the EarPod was audible over the phone.

### Preview volume control (2026-12-23)

The [off-ear repeat](../bench/2026-12-23-volume-repeat.log) reached step
19/19 and −40 dBFS. The hard clip clamped 227 samples. The timer muted
the codec with the slider raised. No missed blocks were reported.

The preview now applies 19 steps of attenuation after limiting, from −36
to 0 dB. The previous maximum and −40 dBFS ceiling are unchanged. All
75 host tests passed and normal, fixture and preview built. The host tests
cover all steps and reduction within one DSP block after a target change.

The [first window](../bench/2026-12-23-volume.log) expired at minimum.
The [live run](../bench/2026-12-23-volume-live.log) showed a rise from
−59.4 to −20 dB, then a ramp to −6 dB. On the way down the current gain
matched the sampled targets through −30 dB. The timer muted playback with
the slider at step 4. No missed blocks, slider faults or hard clips were
reported. Serial readings do not measure acoustic levels or end-to-end delay.

### Live speech after DAC routing fix (2026-12-22)

The [serial log](../bench/2026-12-22-speech-dac.log) shows nine consecutive
speech windows at the −40 dBFS ceiling, with 703 samples clamped. During the
pause peaks fell to −60 to −64 dBFS. No missed blocks or slider faults were
reported. Lowering the slider locked the preview and muted the codec.
The log records digital levels, not speech intelligibility.

### Melody after DAC routing fix (2026-12-22)

The builder confirmed hearing Ode to Joy through the right EarPod.
The [right-channel replay](../bench/2026-12-22-melody-dac.log) reached
−41.3 dBFS with zero digital clips. At 14.27 s the controller reported
DISARMED with the slider still raised, before the host sent its final mute.
The builder reported accidentally disconnecting the slider ground wire,
consistent with the disarm. The corrected mic preview was restored and
verified muted.

### Headphone source and tone detection (2026-12-22)

The pinned Teensyduino 1.62 library sets SELECT_HP when asked to select
the DAC. That selects line-in per the [SGTL5000 datasheet, p. 39](https://www.nxp.com/docs/en/data-sheet/SGTL5000.pdf#page=39).
The old banner reported the intended source without checking it. The shared
codec driver now clears bit 6 of CHIP_ANA_CTRL and checks the source and
mute bits on the chip during setup and mute changes.

With the 100 Ω / 10 Ω lead and the right EarPod placed by the rear mic,
the temporary diagnostic alternated silence with right-only tones at
1033.6 and 1722.7 Hz (two bursts each, −41.4 dBFS peak). In the
[original run](../bench/2026-12-22-tone.log) neither tone stood out.
[After the fix](../bench/2026-12-22-tone-dac.log) the rear mic measured
22.4 and 36.0 dB above the respective silent baselines (median on minus
median off in dB). The front channel measured both tones more strongly.
Verify mic positions and channel labels before interpreting that difference.
These are narrowband digital readings, not calibrated SPL.

In PROBE lines, bin 0 denotes silence and bins 3 and 5 select the tones
at 3 and 5 cycles per 128 samples. The last four columns give front 3,
front 5, rear 3 and rear 5 in dBFS over the central 256 blocks of each slot.
The [first distance check](../bench/2026-12-22-tone-control.log) timed
out with the slider down and contains no tone measurements.

### Attenuator change (2026-12-22)

The builder reported continuity on both plug conductors and expected
resistance readings with the original W3 lead. Mac playback was inaudible
through that lead and audible after replacing the 1 kΩ series resistor with
100 Ω, keeping the 10 Ω shunt. This is a bench configuration only.

The [right-channel melody repeat](../bench/2026-12-22-melody-100ohm.log)
peaked at −41.3 dBFS again with zero digital clips. The builder could
not hear the melody off-ear with the 100 Ω series resistor. The mic preview
was restored and verified muted. The log does not measure EarPod sound level.

### Slider recovery and bench preview (2026-12-22)

The builder confirmed ACTIVE → FAULT → DISARMED → ARMED → ACTIVE after opening
and reconnecting the slider ground and rearming. The optional preview firmware
adds a timed, uncalibrated live mic route. Physical playback, timeout, acoustic mute
and output levels remain unverified. Prompts 3 and 4 remain pending.

The [27-second preview log](../bench/2026-12-22-preview.log) records a
slider raise, speech, pause and slider-down mute. The codec reported hp on.
Nine consecutive speech windows peaked at −40 dBFS with up to 21.2 dB of
limiter reduction and 1,103 samples clamped to the integer ceiling overall.
Peaks fell to −71.2 dBFS during the pause. No missed blocks were reported.
Slider-down locked the preview and the final serial mute check showed
hp muted and silent digital output. No analog or acoustic capture was made.

A temporary right-channel melody test bypassed the front mic. The codec
reported headphones on and the DSP peaked at −41.3 dBFS with zero clips.
The builder heard no melody from the right EarPod on the first run or
from the left EarPod on a repeat at the same digital peak. Both runs
drove only the right channel. Left silence is expected with W3 wiring.
Right acoustic output remains unconfirmed. The original mic preview was
restored and verified muted after both runs.

### Prompt 1 bring-up (2026-12-12)

- The bench mics are Adafruit **SPH0645LM4H** breakouts, the drop-in replacement for the discontinued ICS-43434 the plan was written for. The silkscreen order is 3V, GND, BCLK, DOUT, LRCL, SEL; the wiring diagrams were redrawn to match.
- Each mic carries a DC offset of about −1700 to −1850 LSB (16-bit), which reads about −25 dBFS peak in a quiet room.
- With the Teensy's default fast clock pad drive, the right-slot (SEL high) mic lost bit-count lock on breadboard jumpers; the left-slot mic did not. Fixed by a soft pad drive (2/7, slow) on pins 3 and 4. No bit shift is needed in either slot. If right-slot garbage returns on a new cable, suspect clock edges first, then run the `i2sprobe` env.
- Front and rear channels identified and labelled.

### Muted input stability (2026-12-21)

The [65-second serial log](../bench/2026-12-21-muted.log) from normal build `e8cb67707f52` passed [the read-only check](../../scripts/muted_check.py). Both mic channels reported throughout. The device reported zero missed blocks, peak CPU 0.9% and peak audio memory 4/12. The controller stayed disarmed with blank calibration. All 68 native tests passed. The serial checker also passed synthetic clean and damaged log tests.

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

All constants live in [`lib/cros_core/src/cros/limits.h`](../../lib/cros_core/src/cros/limits.h).

## Deviations from the plan

- **SPH0645LM4H mics instead of ICS-43434** (discontinued). Pin order differs; wire by the printed names.
- **DC block before gain.** The SPH0645 DC offset (near −25 dBFS) needs a first-order 20 Hz high-pass ahead of any gain. The plan's baseline only had an optional low cut in Prompt 7.
- **Soft I²S2 clock pad drive** on pins 3 and 4, for the right-slot lock problem above.
- **`i2sprobe` env** added: a raw 32-bit I²S2 word dump for checking mic timing on a new cable.

## Companion track: stock smart glasses

- Brilliant Labs Halo ordered at $399 in December 2026. Delivery date unknown; Discord buyers report waits of months.
- Asked on Raven's Discord (December 2026) whether Prism exposes each microphone individually. No answer yet; Prism is deferred until it does.
- Not started on hardware. Prep that doesn't need the glasses: the Zephyr west workspace, a build of tag `0.8.33`, and the bench fixtures. See the [prototype plan](smart-glasses-cros/prototype-plan.md).
