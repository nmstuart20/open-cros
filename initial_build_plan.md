# Open-source CROS glasses build plan

Dec 3, 2026 · @Nick Stuart

The glasses should make a talker on the deaf side easier to understand while leaving the hearing ear open to the room. CROS stands for *contralateral routing of signal*. This prototype picks up sound on the left and plays it at the right ear. Both microphones on the left temple serve that same route. The project measures speech understanding in different directions because routing can also bring unwanted noise across. [ASHA hearing aid guide](https://www.asha.org/Practice-Portal/Professional-Issues/Hearing-Aids-For-Adults/) · [CINGLE speech-in-noise trial](https://pubmed.ncbi.nlm.nih.gov/39820302/)

**Start here.** The Phase 1 build hardware is ordered. The remaining planned purchase is the miniDSP EARS. While waiting for it, bring up one microphone, confirm its signal over USB serial, then verify the second microphone has its own channel. Leave the EarPods off-ear throughout bench testing.

**Wiring.** The [wiring guide](docs/wiring/README.md) has a diagram and checklist for the hardware at each step.

## Roadmap and budget

| Phase | What to build | Evidence to move on | Time | Estimated cost (USD) |
| --- | --- | --- | --- | --- |
| 1. Bench | Teensy, left mics, right EarPod | Measured latency, output limits, mute and one-hour stability | 4–6 weeks | ~$193 already ordered, plus ~$300–400 for EARS |
| 2. Neck pod | Same audio path on battery | Two-week personal comparison after self-fit, with useful listening situations identified | 6–8 weeks | ~$145 allowance, plus ~$125 if a calibrated room mic is needed |
| 3. Tethered glasses | Mics and output on frames, processor in pod | Repeatable benefit in the frame and working hinges after 1,000 cycles | 2–3 months | $200–400 |
| 4. Self-contained glasses | Low-power electronics in temples | ≥14 h measured runtime, ≤55 g worn weight, audio checks pass | 4–6 months | $1,000–2,500 |
| 5. Validation | Three independent builds | Repeatable bench results and documented builder feedback | 2–3 months | $300–1,000 |
| 6. Release | Reproducible open-source reference design | Another builder can reproduce a tested revision | Open-ended | Depends on release path |

Allow roughly 10–15 months at 5–8 hours/week and $2,100–4,800 through Phase 5, including ordered parts and EARS, before tax, shipping or video production. These are planning allowances. miniDSP lists EARS at $299 direct before delivery. [EARS specifications and price](https://www.minidsp.com/products/acoustic-measurement/ears-headphone-jig)

## Phase 1 — Prove a single route on the bench

Left front mic → Teensy I²S2 input → fixed gain → limiter → audio adaptor on I²S1 → passive attenuator → right EarPod. Use the rear mic for matching now and directionality later.

### 1. Lay out the ordered parts

| Use now | Set aside |
| --- | --- |
| One Teensy 4.1 with headers, Rev D audio adaptor, two 14-pin sockets, Micro-USB data cable | Second Teensy for the neck pod |
| Two Adafruit ICS-43434 breakouts (#6049), breadboard, jumpers and glasses/perfboard mount | Two spare breakouts for the pod or replacements |
| 3.5 mm EarPods, stereo extension cable, resistors and a 10 kΩ linear slide pot ([Adafruit 4271](https://www.adafruit.com/product/4271)) for gain and mute | Keep the bench output cable paired with its measured EarPods |

The budget assumes access to a soldering iron and multimeter. For acoustic tests, also provide a playback speaker, Room EQ Wizard (REW) and a way to record both EARS channels together. Python with NumPy and SciPy can analyze the recordings.

### 2. Bring up the input, then the output

1. Set up a PlatformIO project for Teensy 4.1 with three environments: the wearable firmware, a bench-only fixture firmware and native host tests. Keep the DSP and control logic in plain C++ with no Arduino dependencies so the host tests and the Teensy build compile the same code. Start with the stock Teensy Audio library at 44.1 kHz and 128 samples/block. Set the block size as a build flag so it reaches the core, library and sketch together. Record the platform, framework and library versions. If PlatformIO's bundled Teensyduino lags a feature you need, arduino-cli with a build script also works. Use `AudioInputI2S2` for the digital mics, `AudioOutputI2S` for the adaptor and `AudioControlSGTL5000` for the codec. [PJRC audio adaptor](https://www.pjrc.com/store/teensy3_audio.html) · [I²S2 input driver](https://github.com/PaulStoffregen/Audio/blob/master/input_i2s2.cpp)
2. With USB unplugged, wire the front mic using the table below. Power up and watch its peak level over serial while making sound near the port. Power down, add the rear mic, then excite each mic at close range and verify which channel responds more strongly. Label the leads **front** and **rear**. [Mic pinout](https://learn.adafruit.com/adafruit-i2s-mems-microphone-breakout/pinouts) · [Teensy I²S2 clock pins](https://github.com/PaulStoffregen/Audio/blob/master/output_i2s2.cpp)

   | Mic pin | Teensy 4.1 connection |
   | --- | --- |
   | 3V, GND | 3.3 V and board ground |
   | BCLK | Pin 4, shared clock |
   | LRCL / WS | Pin 3, shared word select |
   | DOUT | Pin 5, shared data into Teensy |
   | SEL | Front to GND (left slot), rear to 3.3 V (right slot) |
   | Pull-down | One 100 kΩ from pin 5 to ground for the shared data line, unless the breakout schematic already shows one |

3. Start with short jumpers. The mics need 64 bit clocks per stereo frame (about 2.82 MHz at 44.1 kHz). Each mic stops driving the data line outside its slot, and the pull-down holds the line low then. Without it, the empty slot floats and reads noise when only one mic is fitted. If a channel is missing or corrupt, check SEL, clocks, data and the pull-down before changing DSP. On the glasses mount, leave both bottom ports exposed, space them about 10–15 mm front to back and record the actual port-to-port distance. Verify the signals again on the final cable. [ICS-43434 datasheet, p. 12](https://cdn-shop.adafruit.com/product-files/6049/6049_DS-000069-ICS-43434-v1.2.pdf)
4. With power off, identify the right driver and return through the extension using the meter. The Apple headset has four contacts. Ring 1 is right, ring 2 is the shared return, and the sleeve serves the headset mic. Check the actual mating contacts. Build an L-pad attenuator in the right signal lead: a series resistor from the codec output, then a shunt resistor across the EarPod driver. Leave the left driver disconnected. EarPod impedance changes with frequency, so a series resistor alone would attenuate some frequencies more than others. The low-value shunt makes the attenuation depend mostly on the two resistors. Start with high attenuation and low codec gain. **Keep the adaptor headphone return (HP_VGND) isolated from board ground and grounded test equipment.** Use the EARS microphones for acoustic capture. [SGTL5000 pin definitions](https://www.pjrc.com/teensy/SGTL5000.pdf) · [TI headset connector diagram, p. 21](https://www.ti.com/lit/ds/symlink/ts3a225e.pdf)
5. Start muted. Route the front mic only to the right output through a fixed gain, a final peak limiter and a hard clip at the limiter ceiling. The limiter has no lookahead, so the clip guarantees that no sample exceeds the ceiling. Disable codec bypass paths. Use the slide pot as the only physical control. The bottom of its travel is mute, and raising it selects bounded gain in fixed steps. Add fade-in on deliberate enable and watchdog recovery to mute. Deliberate enable means the firmware has seen the slider at the bottom since boot and then sees it raised. A slider left up at power-up or after a reset stays muted until it's pulled down and raised again. Solder leads to the slider rather than pushing it into the breadboard. Fit a high-value pull-down on the wiper so an open wiper or open top leg reads as mute. A small resistor in the top leg keeps normal full travel below the rail, so a reading at the rail (open ground leg) can be treated as a fault and muted. Feed the watchdog only when both the main loop and the audio update have made progress. If the audio update stalls, the output DMA keeps replaying its last buffer as a buzz until the watchdog resets the board. A watchdog reset restarts the Teensy but not the SGTL5000, so keep the codec headphone output muted from power-up until deliberate enable. Load muted defaults for corrupt or out-of-range saved settings. Keep the attenuated output lead within reach as a physical disconnect even if firmware hangs.

### 3. Measure on EARS

Use the serial-number-specific **RAW** mic calibration and sensitivity for each ear, the matching input gain and 48 kHz capture. Disable input processing and check for clipping. Photograph the mounting position and record the gain settings, firmware revision, attenuator resistor values and EarPod identity alongside the raw recordings. EARS is a headphone test fixture. Open-fit placement affects the result, and your own ear canal can produce a different level than the fixture. The margins below absorb that difference, so keep them fixed. [EARS calibration files](https://www.minidsp.com/products/acoustic-measurement/ears-headphone-jig) · [EARS setup manual](https://www.minidsp.com/images/documents/EARS%20User%20Manual.pdf)

For output tests, record the loudest **unweighted acoustic peak** (dB SPL relative to 20 µPa) and the RMS level over a stated interval. Use the peak, including transients, for the two provisional ceilings below. Leave margin for uncertainty and reseating. These targets cover device-generated sound on this fixture. The open ear also receives room sound, and exposure depends on level and duration. [NIOSH noise exposure guidance](https://www.cdc.gov/niosh/bulletin/2022/save-your-hearing-day.html)

- [ ] **Passive cap ≤90 dB SPL peak.** On the fixture only, inject a test signal after the limiter with the codec at its highest hardware gain. Ramp up from low level. Run full-scale stepped tones across the reproducible audio band, including 1 kHz and response peaks, then broadband noise and bursts. Adjust the attenuator resistors and repeat at several plausible EarPod positions. Keep the highest result. Secure the measured attenuator in the wearable signal path so plugging in the earpiece always includes it.
- [ ] **Firmware limiter ≤85 dB SPL peak.** Restore the normal signal path. Use the measured relationship between digital level (dBFS) and fixture output to choose the limiter threshold. At maximum allowed settings, drive the limiter with tones, bursts and broadband input and verify the ceiling across placements. The hard clip bounds the digital samples, but peaks between samples and EarPod resonance can push the acoustic peak above what the sample peak predicts. That is why the threshold comes from fixture measurements with margin. Keep test-tone injection out of the wearable firmware.
- [ ] **Mic-to-ear latency ≤3 ms** (provisional fallback ≤5 ms, see section 4). Put the front mic beside the left EARS canal opening and the EarPod in the right ear. Play short chirps near the left mic and shield the right ear from the speaker. Record both ears together. With routing muted, check how much direct sound reaches the right ear. With routing on, correlate the left reference with the routed arrival on the right. Correct for unequal source-to-input distances (about 0.29 ms per 10 cm). At 48 kHz, 144 recorded samples span 3 ms. Report the range across restarts. If leakage obscures the routed arrival, change the geometry and repeat.
- [ ] **Response and hiss documented.** With positions and gain fixed, sweep with routing on and muted. The level difference shows how routing changes the *total sound at the ear*. For the routed response alone, isolate the output from the stimulus speaker. With the speaker silent, compare operating noise against the muted fixture floor.
- [ ] **Faults recover muted.** Capture boot, boot with the slider left up, slider mute/unmute, unplug/replug, power loss, bad settings and a forced hang on EARS. Check that each fault silences the output, restart requires deliberate enable, and transients stay under the passive ceiling.
- [ ] **One hour with zero dropouts.** Run continuous input through the intended chain. Count missed audio blocks, log peak processor and memory use, and check the recording for gaps and repeated blocks.

### 4. Tune only after the baseline works

- Measure delay with stock buffering first, but expect 128 samples to fail. One block spans 2.9 ms and the library holds about two blocks before the codec and mic filters add their own delay, so expect roughly 6–7 ms. Treat 128 as a functional baseline. Plan on 32 or 16 samples, since 64 is likely still over 3 ms. Rebuild the core, library and sketch cleanly with the same block size for each variant. At 44.1 kHz, 16 samples span 0.36 ms. Keep the largest stable block size that passes.
- If no stable block size meets 3 ms, record the best stable result. Accept it provisionally only if it is ≤5 ms, and note it in the bench report. More delay makes the routed and direct sound blur together more noticeably, so revisit it in the Phase 2 listening comparison.
- Save the flat, fixed-gain build at the selected block size. As a first EQ experiment, try gently reducing routed gain below about 1 kHz and measure the response. Repeat output, latency and soak tests for the configuration that advances.
- For the second mic, use the USB audio diagnostic build to record both channels together in REW or Audacity, with the source equidistant from the ports. Save relative level and phase versus frequency. Repeat after swapping positions to check how much of the difference comes from placement.

**Bench completion.** Save the wiring photo, firmware settings, level and latency traces, fault captures and soak log. Passing these checks completes Phase 1 off-ear.

**Self-fit before personal listening.** You set the gain yourself, so the fixture-verified ceilings (≤90 dB passive, ≤85 dB limited) are the only output limits. Never raise them to get more loudness.

1. Before the first self-fit, record a baseline for the right ear with the self-administered digits-in-noise test ([Prompt 9](phase_1_coding_prompts.md#9-build-the-digits-in-noise-self-test)), played over the same speaker at a fixed position and level. Repeat it monthly and after any session that leaves ringing or fullness. If the score worsens, stop routed listening until it recovers.
2. Sit in a quiet room. Start with the slider at the bottom (muted) and the measured attenuator in the lead, then insert the right EarPod.
3. Play a recorded talker at conversational level on your left. Raise the slider one gain step at a time. The firmware quantizes it into fixed steps, for example 2 dB, and reports the step over serial. Stop at the lowest step where left-side speech is clearly audible without sounding louder than the same talker played on your right.
4. Play a loud passage at the left mic to check that limited peaks are comfortable. Back off one step if they are not.
5. Log the gain step, firmware build, attenuator, EarPod and date. This is the starting setting for Phase 2.

Repeat the self-fit, and the Phase 1 output checks, whenever the earpiece, attenuator, codec gain or firmware ceiling changes.

### Optional DSP experiments on the bench

Once the fixed-gain route passes Phase 1 on the hardware, use it as the control. The first opportunity is **after Prompt 7, before packaging the pod**. Phase 2 can proceed with fixed gain. Keep the bench rig available so a problem discovered during the pod trial can be reproduced there. [Optional coding prompt](phase_1_coding_prompts.md#8-optional-bench-dsp-experiment)

| If the baseline shows… | Try one change | Compare against fixed gain |
| --- | --- | --- |
| Handling the glasses sends low-frequency thumps to the output | A high-pass filter around 150 Hz | Replay the same handling recording and speech. Measure the change in thump peak and speech response. Test separately from the broader 1 kHz EQ. |
| Soft speech is weak at a gain that works for ordinary speech, and louder inputs frequently hit the limiter | Wide dynamic range compression (WDRC) | Match the two outputs for ordinary speech, then play the same clip at soft, ordinary and loud input levels. Plot output versus input and check limiter activity and recovery after a loud passage. |
| Hiss builds up in pauses | Downward expansion | First mute the digital mic signal while keeping the output stage active. If the hiss persists, investigate the output stage or fixture floor. If it falls, compare pause noise and the start and end of quiet words with expansion on and off. |

Use host replay to screen each idea, then run promising variants on the Teensy with the right EarPod on EARS. Keep placement, codec gain, passive attenuator, block size and final limiter fixed. Record the baseline and variant with the same stimulus. Repeat the Phase 1 bench checks for a candidate that advances. In Phase 2, after the self-fit, compare that candidate with fixed gain on speech understanding and comfort, including speech and noise from opposite sides.

## Phase 2 — Put the proven route in a neck pod

1. **Package the baseline.** Use the spare Teensy, a second Rev D adaptor, a USB power bank, enclosure, strain relief and reachable output disconnect. Keep the bench rig assembled. The left mic cable needs at least five electrical connections (3.3 V, ground, BCLK, WS and data) with SEL strapped locally. Start short, route a ground return alongside the clocks and test the actual wearable length while flexing it. Try 33 Ω series termination at the clock source if needed. Repeat the Phase 1 bench checks on the assembled pod under battery power before the self-fit.
2. **Compare listening conditions.** After the self-fit, begin seated at the logged starting setting. Stop for discomfort, ringing, feedback or unexpected transients and investigate before resuming. Over two weeks, build toward the original two-hour daily goal as tolerated. Compare on and muted in the *same session* with the digits-in-noise tool, alternating order and keeping speaker positions and levels fixed. Record the speech reception threshold (SRT), duration, comfort and preference. Treat differences smaller than the spread of your own repeated baseline runs as no change. Test speech on the left/noise on the right **and** speech on the right/noise on the left. Include an unaided run with the EarPod removed to check whether its fit masks natural hearing. [CINGLE trial conditions and results](https://pubmed.ncbi.nlm.nih.gov/39820302/)
3. **Try one improvement at a time.** Start with fixed two-mic directionality using the measured spacing and matching data for the installed pair. Plot front, rear and side response under the same conditions. Compare speech scores with the single-mic baseline. Add a wind fallback to one mic if warranted. A Bluefruit LE UART Friend can tune bounded presets. Optional microSD logging records levels, gain and faults outside the audio callback. Repeat the soak with BLE and logging active.
4. **Evaluate output choices on the fixture first.** Keep the EarPod as the reference. The proposed Knowles RAQ-33985-B148 receiver with an open dome needs secure retention, a matched attenuator, its own fixture output checks and a new self-fit before wear. Evaluate a donor frame's open-ear speaker in Phase 3 when its position is known.

**Smart routing (stretch).** Once the pod works with fixed routing, add a right-side electret reference mic on the audio adaptor's mic input. Its signal controls how much left-side audio reaches the EarPod. Keep the reference out of the playback mix. Calibrate the two sides against the same source and check timing over restarts and long captures. First log the estimated background level in each frequency band on each side. Replay scenes with speech and noise on opposite sides and inspect when the controller would turn down a left-side band. If the estimates follow the noise without suppressing left-side speech, enable bounded per-band attenuation on the bench and compare it with fixed routing on EARS.

**Move on when** the pod passes the Phase 1 tests on battery and the diary identifies at least three situations where routing is preferred, plus situations where mute helps. If the comparison shows little benefit, revisit fit, gain and routing before designing a frame.

## Phase 3 — Move the acoustics into glasses

- Fit the mics and output to inexpensive donor frames with the neck pod still attached. Use the ordered microphone boards for mock-ups. The ICS-43434 is discontinued. Before laying out a custom mic PCB, qualify an available part for bus timing, sensitivity, phase match and port geometry. [Adafruit discontinuation notice](https://www.adafruit.com/product/6049)
- Compare the frame speaker against the EarPod baseline. Check leakage, feedback as a hand approaches the temple, occlusion and comfort. Re-run the bench tests and the self-fit for the selected output.

### Smart routing in the glasses

1. **Control the routed gain by frequency band.** Mount the reference mic on the right temple and repeat the two-side calibration in the frame. Try the proposed Linkwitz–Riley crossover and measure the recombined response and latency at unity gain. Use the background estimates to attenuate a routed band when persistent left-side noise exceeds right-side noise. Smooth gain changes and use separate thresholds for engaging and releasing attenuation (hysteresis). Keep the final limiter and a selectable fixed-routing mode.
2. **Test own voice and wind.** Check whether speaking makes the controller turn down the next talker's first words. Experiment with holding the gain during detected own speech. Exercise the wind fallback and return to the measured fixed-routing preset if the reference signal becomes unreliable.
3. **Decide whether to enable it.** On the bench, replay the same scenes with fixed and smart routing. Check per-band gain logs, output peaks, latency and dropouts. After a self-fit, compare digits-in-noise SRTs with **speech left / noise right**, then **speech right / noise left**. Carry smart routing forward if it reduces the cost of routing left-side noise while preserving the benefit for a left-side talker. Include car and restaurant observations in the diary.

**Move on when** the selected frame passes the audio checks, the cable still works after 1,000 hinge cycles, and two weeks of comparison favor wearing the frame over the earhooks. Record which routing mode advances and the listening results behind that choice.

## Phase 4 — Remove the pod

Prototype the portable DSP on low-power development kits (nRF5340, Alif or Ambiq candidates). Replay the same recorded inputs, agree on output tolerances against the Phase 3 baseline and compare measured current with the mics, driver and radio active. Select the chip before committing to a rigid-flex layout.

Budget energy at the battery. Two hypothetical 120 mAh cells at 3.7 V hold about 0.89 Wh nominal, or 63 mW average over 14 h *before* losses and reserve. Measure usable energy and full-system draw. Design cell protection, charging, short-circuit protection, hinge strain relief and skin-contact temperature checks around the chosen pack. Verify charging and single-fault behavior off-head before wear.

**Move on when** an assembled frame lasts ≥14 h on a representative workload, weighs ≤55 g including lenses and batteries, charges in its cradle, matches the replay baseline and passes the bench checks and a self-fit.

## Phase 5 — Validate repeatability

Build three units from one tagged revision. Repeat output, latency, fault, runtime, heat and sweat/splash checks on each. Document the range, failures and repairs. Repeat your speech-in-noise comparison on each unit, using the same conditions as Phase 2.

Invite 3–5 builders to attempt **bench replication** from the public files and record where instructions or results diverge. Before recruiting anyone for a wear study, obtain qualified clinical and regulatory review of the protocol, consent and applicable U.S. human-subject/IDE requirements. Keep logs opt-in. Use the study's defined outcomes to report what was observed. [FDA investigational device study guidance](https://www.fda.gov/medical-devices/investigational-device-exemption-ide/faqs-about-investigational-device-exemption)

**Move on when** all three units meet the applicable targets, at least three builders reproduce the bench procedure, and the repository documents the tested configurations, limitations and unresolved issues.

## Phase 6 — Release the reference design

Tag the tested firmware, editable PCB and frame files, BOM with qualified substitutions, build instructions, licenses, calibration procedure and example measurements. Use the measurements and independent builds as demonstrations for the planned video series.

Obtain the planned written outside-activity approval from Booz and keep employer resources and IP separate throughout the project. Treat selling finished glasses as a separate decision. Before distribution or medical claims, get advice on the intended use, market, applicable device classification, quality and radio requirements. U.S. OTC hearing aids are intended for adults with perceived mild-to-moderate hearing loss. Confirm the pathway for this particular design and obtain the separate outside-activity approval contemplated for sales. [FDA hearing aid categories](https://www.fda.gov/hearing-aids)
