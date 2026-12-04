# Phase 1 coding prompts for the CROS bench prototype

Use these prompts in order from the repository root. Each block is a task for a coding CLI to implement and verify. If you start a fresh session, point it at this file, the [build plan](initial_build_plan.md), and the number of the next prompt. You can write and host-test all the software while waiting for the miniDSP EARS. The physical checks below require the bench rig.

**DSP scope.** The baseline routes the front mic through fixed gain and a final peak limiter to the right EarPod. Prompt 7 compares block sizes and optionally tests a gentle low-frequency cut. After the fixed-gain build passes its physical bench checks, Prompt 8 lets you investigate rumble, compression or hiss on the same rig. Choose an experiment when you have an observation to test.

### 1. Build the input-only firmware

```text
Read Phase 1 of initial_build_plan.md and inspect the repo. Implement the
first bring-up sketch for the ordered Teensy 4.1, Rev D audio adaptor and
two ICS-43434 breakouts. Use the stock Teensy Audio library, 44.1 kHz and
128-sample blocks. Start with headphone output muted.

Use AudioInputI2S2. BCLK is pin 4, WS is pin 3 and shared data is pin 5.
Front is the left slot and rear is the right slot. Print separate peak
levels in dBFS over USB serial at a readable rate. The sketch must work
with only the front mic fitted and with the serial monitor disconnected.

Provide a reproducible CLI build command and record the actual board
package and library versions. Compile for Teensy 4.1 if the toolchain is
available. Document the exact upload and serial-monitor commands for the
operator. Leave flashing and signal playback as explicit bench actions
throughout these tasks. Report what ran and what still needs hardware.
```

**First bench check, before EARS arrives.** Run the input sketch with the EarPods disconnected. Make a sound close to the front port, add the rear mic with power off, then repeat at each port. Confirm the labels before using either channel for DSP.

### 2. Implement the fixed-gain route and mute controls

```text
Extend the bring-up firmware with the Phase 1 audio path. Keep both input
meters. Route only the front mic through bounded gain and a zero-lookahead
sample-peak limiter to channel 1 (right) of AudioOutputI2S. Drive channel
0 with silence. Configure AudioControlSGTL5000 for the DAC path, disable
analog bypass and bound the codec gain. Put all adjustable DSP gain
before the limiter. Keep the limiter ceiling in dBFS.

Implement the mute button, bounded 10 kΩ pot and a small USB serial
interface for status, mute, deliberate enable and bounded gain changes.
Choose free control pins and document them. Boot and watchdog recovery
start muted. Enabling ramps up from zero. An invalid setting, stuck
enable button or saved preset must never unmute the device at startup.
Version and checksum any persisted settings and validate their ranges.
Keep calibrated ceilings outside the ordinary user controls. Keep
normal output muted until a valid fixture-derived calibration is supplied.

Test the sample-processing and control logic on the host with silence,
positive and negative full scale, abrupt gain changes, block boundaries
and corrupt settings. Verify the ceiling, channel routing and startup
behavior. Compile the sketch. Identify which mute and watchdog behaviors
still require observation at the physical output.
```

### 3. Build the fixture-only output test

```text
Implement a separate bench firmware target for measuring the actual
attenuator and EarPod on EARS. Reuse the normal DSP and codec code. Give
the operator two clearly named tests. The passive cap test injects a
known signal after the limiter and can exercise maximum codec gain.
The limiter test injects before the normal gain and limiter at the
maximum allowed operating settings, using a candidate calibration.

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
calibration identity, resistor, earpiece, codec gain and firmware build.
Keep the highest peak across runs. Use the measured worst-case transfer
and an explicit uncertainty margin to calculate a candidate digital
limiter ceiling. Require a separate measured limiter run to verify it.
Compare fixture peaks with the 90 dB passive and 85 dB limited targets.

Host-test with synthetic signals of known RMS and peak pressure, including
clipping and missing calibration cases. Label generated data as synthetic.
Give exact example commands for processing a real session.
```

**First EARS session.** Fit the right EarPod and its fixed attenuator to the fixture. Run the passive-cap test first, then use the measured transfer to set and verify the limiter. Keep the EarPods off-ear for these runs. Preserve the recordings even if a test fails.

### 5. Measure delay, response, hiss and mic matching

```text
Extend the bench tools with these four measurements and example commands.

1. Latency: generate repeatable chirps. Analyze one simultaneous stereo
   EARS capture per run, with left as the source reference and right as
   the routed output. Use a muted control to identify direct leakage.
   Correct for the signed path-length difference, flag ambiguous peaks
   and report samples and milliseconds across chirps and restarts. Compare
   the worst valid run with 3 ms. Test with a synthetic 144-sample delay
   at 48 kHz, an over-limit case and a leakage-dominated case.
2. Response: compare matched routing-on and muted sweeps. Plot the change
   in total sound at the ear. Label an isolated routed sweep separately.
3. Hiss: compare routed and muted recordings with the speaker silent,
   using the same gain, frequency band and interval. Flag results limited
   by the fixture or room noise floor.
4. Mic matching: implement a short simultaneous capture of both Teensy
   input channels and export the samples with channel order and rate.
   An off-ear diagnostic that buffers a short capture in RAM and exports
   it after acquisition is sufficient. From equidistant-source captures
   with positions swapped, report front/rear gain and phase versus
   frequency, flag low-SNR bands and save the table for Phase 2.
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

Provide an off-ear fault-test procedure covering boot, button and serial
mute, power loss, unplug/replug, bad settings and a forced hang. Provide
a bench-only trigger for faults that cannot otherwise be reproduced.
Verify watchdog behavior when audio progress stops. Pair each event with
its EARS capture to check transients and recovery to mute. Produce a
summary with observed results and pending checks. The soak gate needs a
complete hour with zero dropouts on the selected configuration.
```

### 7. Compare tuning options and assemble the bench report

```text
Preserve the fixed-gain, 128-sample build as a reproducible baseline.
Provide clean build variants for 64, 32 and 16 samples where the pinned
toolchain supports them. Verify one block size across core, library and
sketch for each variant. Keep the baseline build environment reproducible.
Add one optional, gentle low-frequency cut below about 1 kHz ahead of the
limiter. Make flat response the default and test the EQ response and
limiter ceiling. Change one variable per comparison.

Run the available host tests and target builds. Give the operator the
commands in bench order. Use actual recordings to select the largest
stable block size that meets the latency target. Compare EQ enabled and
flat at the same gain. Recheck level, latency, faults and soak on the
exact configuration proposed for Phase 2.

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
