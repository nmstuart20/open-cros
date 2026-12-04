# Phase 1 coding prompts for the CROS bench prototype

Use these prompts in order from the repository root. Each block is a task for a coding CLI to implement and verify. If you start a fresh session, point it at this file, the [build plan](initial_build_plan.md), and the number of the next prompt. You can write and host-test all the software while waiting for the miniDSP EARS. The physical checks below require the bench rig.

**DSP scope.** The baseline routes the front mic through fixed gain, a final peak limiter and a hard clip at the ceiling to the right EarPod. Prompt 7 compares block sizes and optionally tests a gentle low-frequency cut. After the fixed-gain build passes its physical bench checks, Prompt 8 lets you investigate rumble, compression or hiss on the same rig. Choose an experiment when you have an observation to test.

**Self-test.** Prompt 9 is host-only Python and needs no rig. Build it any time before the first self-fit, because the right-ear baseline comes before any personal listening.

### 1. Set up the project and build the input-only firmware

```text
Read Phase 1 of initial_build_plan.md and inspect the repo. Set up a
PlatformIO project for Teensy 4.1 with three environments: `normal`
(wearable firmware), `fixture` (bench-only firmware, filled in by
Prompt 3) and `native` (host tests). Put hardware-independent DSP and
control code in a library with no Arduino dependencies that both the
Teensy and native builds compile. Set AUDIO_BLOCK_SAMPLES through build
flags so the core, Audio library and sketch all see the same value, and
print it with the build identity at boot. Record the platform, framework
and Audio library versions PlatformIO resolves. If the bundled
Teensyduino is too old for something these prompts need, stop and say
so before switching to arduino-cli.

Implement the first bring-up sketch for the ordered Teensy 4.1, Rev D
audio adaptor and two ICS-43434 breakouts. Use the stock Teensy Audio
library, 44.1 kHz and 128-sample blocks. Do not instantiate or enable
the headphone output yet.

Use AudioInputI2S2. BCLK is pin 4, WS is pin 3 and shared data is pin 5.
Front is the left slot and rear is the right slot. A 100 kΩ pull-down
holds the shared data line low outside each mic's slot. Print separate
peak levels in dBFS over USB serial at a readable rate. The sketch must
work with only the front mic fitted and with the serial monitor
disconnected. With one mic fitted, the empty slot should read near
zero. Report it as unfitted, not as a level.

Provide reproducible CLI build commands and compile for Teensy 4.1 if
the toolchain is available. Document the exact upload and
serial-monitor commands for the operator. Leave flashing and signal
playback as explicit bench actions throughout these tasks. Report what
ran and what still needs hardware.
```

**First bench check, before EARS arrives.** Run the input sketch with the EarPods disconnected. Make a sound close to the front port, add the rear mic with power off, then repeat at each port. Confirm the labels before using either channel for DSP. If the empty slot is noisy with one mic fitted, check the pull-down.

### 2. Implement the fixed-gain route and mute controls

```text
Extend the bring-up firmware with the Phase 1 audio path. Keep both input
meters. Route only the front mic through bounded gain, a zero-lookahead
sample-peak limiter and a hard clip at the same ceiling to channel 1
(right) of AudioOutputI2S. The clip guarantees no sample exceeds the
ceiling, even if the limiter's attack misses one. Drive channel 0 with
silence. Configure AudioControlSGTL5000 for the DAC path, disable analog
bypass and bound the codec gain. Put all adjustable DSP gain before the
limiter. Keep the limiter ceiling in dBFS. Implement the sample
processing and control logic in the hardware-independent library and
keep the Arduino-side code thin.

The only physical control is a 10 kΩ linear slide pot (Adafruit 4271)
read on one analog input. The bottom of its travel is mute. Above that,
quantize the position into fixed gain steps (for example 2 dB) up to
the bounded maximum, mapping position to dB in firmware because the
taper is linear. Average the ADC and use hysteresis on the mute zone and
on each step boundary so noise and a resting slider cannot chatter.
Deliberate enable means the slider has been seen in the mute zone since
boot and then raised out of it. Boot, watchdog recovery and a serial
mute all start or stay muted until that happens, and a slider left up at
power-up never unmutes. Ramp gain increases from zero or the current
gain at a bounded rate so a fast flick still fades in. Apply decreases
and mute promptly. Wire the pot between 3.3 V and analog ground with a
high-value pull-down on the wiper and a small series resistor in the top
leg. Then an open wiper or top leg reads as mute, and a reading at the
rail (open ground leg) is out of range. Treat an out-of-range reading
as a fault: mute and require re-arming. Add a small USB serial interface
for status (raw reading, step, gain, mute and arm state) and a serial
mute. Serial cannot unmute or change gain in the normal target. Choose a
free analog pin that avoids the audio adaptor, I²S2 and SD card pins
(check the Rev D pinout, which routes an optional volume-pot footprint
to A1), and document the wiring and resistor values. An invalid
setting, a slider left up or a saved setting must never unmute the
device at startup. Version and
checksum any persisted settings and validate their ranges. Keep
calibrated ceilings outside the ordinary user controls. Keep normal
output muted until a valid fixture-derived calibration is supplied.

Keep the codec headphone output muted from codec enable until a
deliberate unmute. A watchdog reset restarts the Teensy but not the
SGTL5000. Feed the watchdog only when both loop() and the audio update
have made progress since the last feed. A stalled audio update leaves
the output DMA replaying its last buffer, and the watchdog must end
that.

Test in the native environment with silence, positive and negative full
scale, abrupt gain changes, block boundaries and corrupt settings.
Verify the ceiling, the hard clip, channel routing, startup behavior,
and that the watchdog-feed logic withholds feeding when either loop or
audio progress stops. For the slider, verify that a slider up at boot
stays muted until pulled down and raised, that serial mute holds until
re-armed, that noise at a step or mute boundary does not chatter, that a
full-travel jump ramps up, and that out-of-range readings mute. Compile the sketch. Identify which mute and
watchdog behaviors still require observation at the physical output.
```

### 3. Build the fixture-only output test

```text
Fill in the `fixture` environment as a separate bench firmware target
for measuring the actual L-pad attenuator and EarPod on EARS. Reuse the
normal DSP and codec code. Give the operator two clearly named tests.
The passive cap test injects a known signal after the limiter and can
exercise maximum codec gain. The limiter test injects before the normal
gain and limiter at the maximum allowed operating settings, using a
candidate calibration.

Support stepped tones, bounded broadband noise and bursts. Each run
starts muted, requires explicit arming, ramps from low level, ends after
a set duration and can be aborted. Log the signal, digital level, codec
gain, injection point and build identity. Compile the generator, bypass
and bench commands exclusively into the fixture target. Verify that the
normal target cannot invoke them, and build both targets.
```

### 4. Turn EARS captures into output measurements

```text
Write a Python bench tool and a short REW/capture recipe for the Phase 1
output tests. Accept 48 kHz EARS recordings and their metadata. Show how
to obtain calibrated pressure using the serial-number-specific RAW mic
calibration, sensitivity and matching input gain. Make the waveform
units explicit. Check the conversion against a known reference and avoid
applying calibration twice. With an unknown scale or clipped capture,
report an invalid measurement.

For each stimulus and seating, report right-ear unweighted acoustic peak
dB SPL and RMS dB SPL over a stated interval. Preserve input file names,
calibration identity, attenuator resistor values, earpiece, codec gain
and firmware build. Keep the highest peak across runs. Use the measured
worst-case transfer and an explicit uncertainty margin to calculate a
candidate digital limiter ceiling. Require a separate measured limiter
run to verify it. Compare fixture peaks with the 90 dB passive and 85 dB
limited targets.

Host-test with synthetic signals of known RMS and peak pressure, including
clipping and missing calibration cases. Label generated data as synthetic.
Give exact example commands for processing a real session.
```

**First EARS session.** Fit the right EarPod and its L-pad attenuator to the fixture. Run the passive-cap test first, then use the measured transfer to set and verify the limiter. Keep the EarPods off-ear for these runs. Preserve the recordings even if a test fails.

### 5. Measure delay, response, hiss and mic matching

```text
Extend the bench tools with these four measurements and example commands.

1. Latency: generate repeatable chirps. Analyze one simultaneous stereo
   EARS capture per run, with left as the source reference and right as
   the routed output. Use a muted control to identify direct leakage.
   Correct for the signed path-length difference, flag ambiguous peaks
   and report samples and milliseconds across chirps and restarts. Compare
   the worst valid run with the 3 ms target and the 5 ms provisional
   fallback. Test with a synthetic 144-sample delay at 48 kHz, an
   over-limit case and a leakage-dominated case.
2. Response: compare matched routing-on and muted sweeps. Plot the change
   in total sound at the ear. Label an isolated routed sweep separately.
3. Hiss: compare routed and muted recordings with the speaker silent,
   using the same gain, frequency band and interval. Flag results limited
   by the fixture or room noise floor.
4. Mic matching: add a USB audio diagnostic mode to the fixture target,
   built with USB type Serial + MIDI + Audio, that streams both Teensy
   input channels to the computer as a 2-channel 44.1 kHz device for REW
   or Audacity. Keep it out of the normal target. Document channel order
   and rate. If USB audio proves unreliable, fall back to buffering a
   short capture in RAM and exporting it after acquisition. From
   equidistant-source captures with positions swapped, report front/rear
   gain and phase versus frequency, flag low-SNR bands and save the
   table for Phase 2.
```

### 6. Exercise faults and run the one-hour soak

```text
Instrument the normal audio path and write a host runner for a one-hour
continuous-input test. Log elapsed time, reset reason, block continuity,
peak CPU and audio memory use. Keep logging outside the audio callback.
Explain which losses the counters detect. Use a known, nonrepeating
test signal and check the output recording for gaps and repeated blocks
that the counters could miss. Detect incomplete recordings and interrupted
serial logs. Test the runner on short synthetic clean and damaged traces.

Provide an off-ear fault-test procedure covering boot, boot with the
slider left up, slider and serial mute, a fast slider flick, an open
pot lead, power loss, unplug/replug, bad settings and a forced hang. Provide
a bench-only trigger for faults that cannot otherwise be reproduced.
Stall the main loop and the audio update separately. Verify that each
stops the watchdog feed, that the repeated-buffer buzz from a stalled
audio update ends at the reset, and that the codec stays muted
afterward. Pair each event with its EARS capture to check transients
and recovery to mute. Produce a summary with observed results and
pending checks. The soak gate needs a complete hour with zero dropouts
on the selected configuration.
```

### 7. Compare tuning options and assemble the bench report

```text
Preserve the fixed-gain, 128-sample build as a reproducible functional
baseline. Expect it to exceed 3 ms: one block spans 2.9 ms and the
pipeline holds about two. Add PlatformIO environments for 64, 32 and
16 samples, and start latency selection at 32 and 16. Verify that each
environment's block size reaches the core, library and sketch, and that
each builds cleanly from scratch. Keep the baseline build environment
reproducible. Add one optional, gentle low-frequency cut below about
1 kHz ahead of the limiter. Make flat response the default and test the
EQ response and limiter ceiling. Change one variable per comparison.

Run the available host tests and target builds. Give the operator the
commands in bench order. Use actual recordings to select the largest
stable block size that meets 3 ms. If none does, report the best stable
result against the 5 ms provisional fallback and stop for a decision.
Compare EQ enabled and flat at the same gain. Recheck level, latency,
faults and soak on the exact configuration proposed for Phase 2.

Generate a Phase 1 report with build identities, settings, calibration,
raw-file references and one result per bench check in the plan. Mark
unmeasured items pending and retain failures. If no bench recordings are
available, deliver the working report command and an empty report template.
```

### 8. Optional bench DSP experiment

Paste this after Prompt 7, or return to it during Phase 2. Replace the two bracketed fields with a baseline observation and the corresponding experiment from the [build plan](initial_build_plan.md#optional-dsp-experiments-on-the-bench).

```text
I observed [what happened, with a recording or run ID if available].
Implement one bench comparison for [150 Hz high-pass, WDRC, or downward
expansion]. Read the experiment table in initial_build_plan.md. Preserve
the measured flat, fixed-gain build. Put the experimental stage before the
final limiter and default it to bypass. Verify that bypass reproduces the
reference output and that the enabled stage respects the digital ceiling.

Reuse the existing replay and measurement tools. Use identical input clips
for the reference and candidate, and match ordinary-speech output when
testing compression. Produce the plot or measurement named in the table.
Give the commands to replay the comparison on the host and repeat it on
the off-ear Teensy/EARS rig. Record the stimulus, parameters and build IDs.
Leave missing fixture results pending. Keep the candidate opt-in for a
Phase 2 listening comparison after it passes the Phase 1 bench checks.
```

### 9. Build the digits-in-noise self-test

Host-only. Build it before the first self-fit; the right-ear baseline in the plan's self-fit section depends on it, and Phases 2–5 reuse it for every listening comparison.

```text
Write a self-administered digits-in-noise (DIN) test in Python for the
right-ear baseline and the listening comparisons in initial_build_plan.md.
I run it alone, so it must present, score and log every trial without a
tester.

Stimuli: synthesize the digits 0–9 with one fixed text-to-speech voice
(macOS `say` is available), or load recordings from a folder. Trim
silence, equalize RMS and save the tokens with checksums. Generate
stationary speech-shaped noise from the long-term spectrum of the digit
set. Record the voice, token checksums and noise seed in each session
log.

Procedure: present random digit triplets in continuous noise, with no
digit repeated within a triplet. Hold the noise level fixed and vary the
digit level. I type the three digits; a triplet is correct only if all
three match. Allow retyping a malformed entry before it is scored. Use a
one-up/one-down track for 24 triplets, with 4 dB steps until the first
incorrect response and 2 dB after. Report the speech reception
threshold (SRT) as the mean SNR from trial 5 onward, including the SNR
the next trial would have used. Offer an unscored practice run. Cap the
digit level at a configured maximum and end the run as invalid if the
track reaches it.

Spatial conditions: send digits and noise to separately chosen channels
of a stereo or multichannel output so two speakers can sit on opposite
sides. Support speech left/noise right, speech right/noise left and
co-located (used for the right-ear baseline). Tag each run with its
condition (routing on, muted, EarPod removed), device build, gain step
and firmware. Generate a seeded session plan that alternates on/muted
order and randomizes the spatial condition order.

Levels: provide a level-check mode that plays the noise alone so I can
measure it at the listening position with a sound level meter or
calibrated mic, and store that measurement in the session. Warn if the
output device or system volume differs from the session that set it.

Results: log trial-level data and SRTs to CSV with timestamps. Provide a
summary command that compares conditions within a session and over
time. It should estimate my test-retest spread from repeated baseline
runs and flag differences smaller than it. It should also flag a
right-ear baseline that worsens beyond that spread.

Host-test with a simulated listener whose psychometric function has a
known SRT, and check that the track converges within a stated
tolerance. Also cover scoring of partial and malformed answers, the
level cap and incomplete runs. Label simulated results as synthetic.
Give the exact commands for a baseline run and an on/muted comparison
session.
```
