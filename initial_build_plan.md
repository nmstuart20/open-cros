# Open-source CROS glasses build plan

Dec 3, 2026 · @Nick Stuart

The glasses should make a talker on the deaf side easier to understand while leaving the hearing ear open to the room. CROS stands for *contralateral routing of signal*. This prototype picks up sound on the left and plays it at the right ear. Both microphones on the left temple serve that same route. The project measures speech understanding in different directions because routing can also bring unwanted noise across. [ASHA hearing aid guide](https://www.asha.org/Practice-Portal/Professional-Issues/Hearing-Aids-For-Adults/) · [CINGLE speech-in-noise trial](https://pubmed.ncbi.nlm.nih.gov/39820302/)

**Start here.** The Phase 1 build hardware is ordered. The remaining planned purchase is the miniDSP EARS. While waiting for it, bring up one microphone, confirm its signal over USB serial, then verify the second microphone has its own channel. Leave the EarPods off-ear throughout bench testing.

## Roadmap and budget

| Phase | What to build | Evidence to move on | Time | Estimated cost (USD) |
| --- | --- | --- | --- | --- |
| 1. Bench | Teensy, left mics, right EarPod | Measured latency, output limits, mute and one-hour stability | 4–6 weeks | ~$193 already ordered, plus ~$300–400 for EARS |
| 2. Neck pod | Same audio path on battery | Two-week personal comparison after fitting, with useful listening situations identified | 6–8 weeks | ~$145 allowance, plus ~$125 if a calibrated room mic is needed |
| 3. Tethered glasses | Mics and output on frames, processor in pod | Repeatable benefit in the frame and working hinges after 1,000 cycles | 2–3 months | $200–400 |
| 4. Self-contained glasses | Low-power electronics in temples | ≥14 h measured runtime, ≤55 g worn weight, audio checks pass | 4–6 months | $1,000–2,500 |
| 5. Validation | Three independent builds | Repeatable bench results and documented builder feedback | 2–3 months | $300–1,000 plus clinical visits |
| 6. Release | Reproducible open-source reference design | Another builder can reproduce a tested revision | Open-ended | Depends on release path |

Allow roughly 10–15 months at 5–8 hours/week and $2,100–4,800 through Phase 5, including ordered parts and EARS, before tax, shipping, clinical visits or video production. These are planning allowances. miniDSP lists EARS at $299 direct before delivery. [EARS specifications and price](https://www.minidsp.com/products/acoustic-measurement/ears-headphone-jig)

## Phase 1 — Prove a single route on the bench

Left front mic → Teensy I²S2 input → fixed gain → limiter → audio adaptor on I²S1 → passive attenuator → right EarPod. Use the rear mic for matching now and directionality later.

### 1. Lay out the ordered parts

| Use now | Set aside |
| --- | --- |
| One Teensy 4.1 with headers, Rev D audio adaptor, two 14-pin sockets, Micro-USB data cable | Second Teensy for the neck pod |
| Two Adafruit ICS-43434 breakouts (#6049), breadboard, jumpers and glasses/perfboard mount | Two spare breakouts for the pod or replacements |
| 3.5 mm EarPods, stereo extension cable, resistors, tactile button and 10 kΩ pot | Keep the bench output cable paired with its measured EarPods |

The budget assumes access to a soldering iron and multimeter. For acoustic tests, also provide a playback speaker, Room EQ Wizard (REW) and a way to record both EARS channels together. Python with NumPy and SciPy can analyze the recordings.

### 2. Bring up the input, then the output

1. Install the Teensy board package in Arduino IDE and start with the stock Teensy Audio library at 44.1 kHz and 128 samples/block. Record the board package and library versions. Use `AudioInputI2S2` for the digital mics, `AudioOutputI2S` for the adaptor and `AudioControlSGTL5000` for the codec. [PJRC audio adaptor](https://www.pjrc.com/store/teensy3_audio.html) · [I²S2 input driver](https://github.com/PaulStoffregen/Audio/blob/master/input_i2s2.cpp)
2. With USB unplugged, wire the front mic using the table below. Power up and watch its peak level over serial while making sound near the port. Power down, add the rear mic, then excite each mic at close range and verify which channel responds more strongly. Label the leads **front** and **rear**. [Mic pinout](https://learn.adafruit.com/adafruit-i2s-mems-microphone-breakout/pinouts) · [Teensy I²S2 clock pins](https://github.com/PaulStoffregen/Audio/blob/master/output_i2s2.cpp)

   | Mic pin | Teensy 4.1 connection |
   | --- | --- |
   | 3V, GND | 3.3 V and board ground |
   | BCLK | Pin 4, shared clock |
   | LRCL / WS | Pin 3, shared word select |
   | DOUT | Pin 5, shared data into Teensy |
   | SEL | Front to GND (left slot), rear to 3.3 V (right slot) |

3. Start with short jumpers. The mics need 64 bit clocks per stereo frame (about 2.82 MHz at 44.1 kHz). If a channel is missing or corrupt, check SEL, clocks and data before changing DSP. On the glasses mount, leave both bottom ports exposed, space them about 10–15 mm front to back and record the actual port-to-port distance. Verify the signals again on the final cable. [ICS-43434 datasheet, p. 12](https://cdn-shop.adafruit.com/product-files/6049/6049_DS-000069-ICS-43434-v1.2.pdf)
4. With power off, identify the right driver and return through the extension using the meter. The Apple headset has four contacts. Ring 1 is right, ring 2 is the shared return, and the sleeve serves the headset mic. Check the actual mating contacts. Wire a fixed series resistor in the right signal lead and leave the left driver disconnected. Start with high attenuation and low codec gain. **Keep the adaptor headphone return (HP_VGND) isolated from board ground and grounded test equipment.** Use the EARS microphones for acoustic capture. [SGTL5000 pin definitions](https://www.pjrc.com/teensy/SGTL5000.pdf) · [TI headset connector diagram, p. 21](https://www.ti.com/lit/ds/symlink/ts3a225e.pdf)
5. Start muted. Route the front mic only to the right output through a fixed gain and a final peak limiter. Disable codec bypass paths. Add a bounded volume control, mute button, fade-in on deliberate enable and watchdog recovery to mute. Load muted defaults for corrupt or out-of-range saved settings. Keep the attenuated output lead within reach as a physical disconnect even if firmware hangs.

### 3. Measure on EARS

Use the serial-number-specific **RAW** mic calibration and sensitivity for each ear, the matching input gain and 48 kHz capture. Disable input processing and check for clipping. Photograph the mounting position and record the gain settings, firmware revision, resistor value and EarPod identity alongside the raw recordings. EARS is a headphone test fixture. Open-fit placement affects the result, and translating it to an individual's ear requires real-ear verification. [EARS calibration files](https://www.minidsp.com/products/acoustic-measurement/ears-headphone-jig) · [EARS setup manual](https://www.minidsp.com/images/documents/EARS%20User%20Manual.pdf)

For output tests, record the loudest **unweighted acoustic peak** (dB SPL relative to 20 µPa) and the RMS level over a stated interval. Use the peak, including transients, for the two provisional ceilings below. Leave margin for uncertainty and reseating. These targets cover device-generated sound on this fixture. The open ear also receives room sound, and exposure depends on level and duration. [NIOSH noise exposure guidance](https://www.cdc.gov/niosh/bulletin/2022/save-your-hearing-day.html)

- [ ] **Passive cap ≤90 dB SPL peak.** On the fixture only, inject a test signal after the limiter with the codec at its highest hardware gain. Ramp up from low level. Run full-scale stepped tones across the reproducible audio band, including 1 kHz and response peaks, then broadband noise and bursts. Adjust the series resistor and repeat at several plausible EarPod positions. Keep the highest result. Secure the measured attenuator in the wearable signal path so plugging in the earpiece always includes it.
- [ ] **Firmware limiter ≤85 dB SPL peak.** Restore the normal signal path. Use the measured relationship between digital level (dBFS) and fixture output to choose the limiter threshold. At maximum allowed settings, drive the limiter with tones, bursts and broadband input and verify the ceiling across placements. Keep test-tone injection out of the wearable firmware.
- [ ] **Mic-to-ear latency ≤3 ms.** Put the front mic beside the left EARS canal opening and the EarPod in the right ear. Play short chirps near the left mic and shield the right ear from the speaker. Record both ears together. With routing muted, check how much direct sound reaches the right ear. With routing on, correlate the left reference with the routed arrival on the right. Correct for unequal source-to-input distances (about 0.29 ms per 10 cm). At 48 kHz, 144 recorded samples span 3 ms. Report the range across restarts. If leakage obscures the routed arrival, change the geometry and repeat.
- [ ] **Response and hiss documented.** With positions and gain fixed, sweep with routing on and muted. The level difference shows how routing changes the *total sound at the ear*. For the routed response alone, isolate the output from the stimulus speaker. With the speaker silent, compare operating noise against the muted fixture floor.
- [ ] **Faults recover muted.** Capture boot, mute/unmute, unplug/replug, power loss, bad settings and a forced hang on EARS. Check that each fault silences the output, restart requires deliberate enable, and transients stay under the passive ceiling.
- [ ] **One hour with zero dropouts.** Run continuous input through the intended chain. Count missed audio blocks, log peak processor and memory use, and check the recording for gaps and repeated blocks.

### 4. Tune only after the baseline works

- Measure delay with stock buffering first. If needed, try 64, 32, then 16 samples using a consistent block size across a clean rebuild of the core, library and sketch. At 44.1 kHz, 16 samples span 0.36 ms. The mic, buffers, filters and codec all contribute to measured delay. Keep the largest stable block size that passes.
- Save the flat, fixed-gain build at the selected block size. As a first EQ experiment, try gently reducing routed gain below about 1 kHz and measure the response. Repeat output, latency and soak tests for the configuration that advances.
- For the second mic, capture both channels simultaneously with the source equidistant from the ports. Save relative level and phase versus frequency. Repeat after swapping positions to check how much of the difference comes from placement.

**Bench completion.** Save the wiring photo, firmware settings, level and latency traces, fault captures and soak log. Passing these checks completes Phase 1 off-ear. Before personal listening, arrange an audiologist-guided fitting and real-ear output check with the actual right-side earpiece. Agree on gain and use limits for that fit. Repeat verification when the output or fit changes. [ASHA fitting and real-ear verification](https://www.asha.org/Practice-Portal/Professional-Issues/Hearing-Aids-For-Adults/)

### Optional DSP experiments on the bench

Once the fixed-gain route passes Phase 1 on the hardware, use it as the control. The first opportunity is **after Prompt 7, before packaging the pod**. Phase 2 can proceed with fixed gain. Keep the bench rig available so a problem discovered during the pod trial can be reproduced there. [Optional coding prompt](phase_1_coding_prompts.md#8-optional-bench-dsp-experiment)

| If the baseline shows… | Try one change | Compare against fixed gain |
| --- | --- | --- |
| Handling the glasses sends low-frequency thumps to the output | A high-pass filter around 150 Hz | Replay the same handling recording and speech. Measure the change in thump peak and speech response. Test separately from the broader 1 kHz EQ. |
| Soft speech is weak at a gain that works for ordinary speech, and louder inputs frequently hit the limiter | Wide dynamic range compression (WDRC) | Match the two outputs for ordinary speech, then play the same clip at soft, ordinary and loud input levels. Plot output versus input and check limiter activity and recovery after a loud passage. |
| Hiss builds up in pauses | Downward expansion | First mute the digital mic signal while keeping the output stage active. If the hiss persists, investigate the output stage or fixture floor. If it falls, compare pause noise and the start and end of quiet words with expansion on and off. |

Use host replay to screen each idea, then run promising variants on the Teensy with the right EarPod on EARS. Keep placement, codec gain, passive attenuator, block size and final limiter fixed. Record the baseline and variant with the same stimulus. Repeat the Phase 1 bench checks for a candidate that advances. In Phase 2, after fitting, compare that candidate with fixed gain on speech understanding and comfort, including speech and noise from opposite sides.

## Phase 2 — Put the proven route in a neck pod

1. **Package the baseline.** Use the spare Teensy, a second Rev D adaptor, a USB power bank, enclosure, strain relief and reachable output disconnect. Keep the bench rig assembled. The left mic cable needs at least five electrical connections (3.3 V, ground, BCLK, WS and data) with SEL strapped locally. Start short, route a ground return alongside the clocks and test the actual wearable length while flexing it. Try 33 Ω series termination at the clock source if needed. Repeat the Phase 1 bench checks on the assembled pod under battery power before fitting.
2. **Compare listening conditions.** After the fitting, begin seated at the agreed low setting. Stop for discomfort, ringing, feedback or unexpected transients and investigate before resuming. Over two weeks, build toward the original two-hour daily goal as tolerated. Compare on and muted in the *same session*, using fresh equivalent speech lists, alternating order and fixed speaker positions and levels. Record words correct, duration, comfort and preference. Test speech on the left/noise on the right **and** speech on the right/noise on the left. Include an unaided run with the EarPod removed to check whether its fit masks natural hearing. [CINGLE trial conditions and results](https://pubmed.ncbi.nlm.nih.gov/39820302/)
3. **Try one improvement at a time.** Start with fixed two-mic directionality using the measured spacing and matching data for the installed pair. Plot front, rear and side response under the same conditions. Compare speech scores with the single-mic baseline. Add a wind fallback to one mic if warranted. A Bluefruit LE UART Friend can tune bounded presets. Optional microSD logging records levels, gain and faults outside the audio callback. Repeat the soak with BLE and logging active.
4. **Evaluate output choices on the fixture first.** Keep the EarPod as the reference. The proposed Knowles RAQ-33985-B148 receiver with an open dome needs secure retention, a matched attenuator and a new fitting before wear. Evaluate a donor frame's open-ear speaker in Phase 3 when its position is known.

**Smart routing (stretch).** Once the pod works with fixed routing, add a right-side electret reference mic on the audio adaptor's mic input. Its signal controls how much left-side audio reaches the EarPod. Keep the reference out of the playback mix. Calibrate the two sides against the same source and check timing over restarts and long captures. First log the estimated background level in each frequency band on each side. Replay scenes with speech and noise on opposite sides and inspect when the controller would turn down a left-side band. If the estimates follow the noise without suppressing left-side speech, enable bounded per-band attenuation on the bench and compare it with fixed routing on EARS.

**Move on when** the pod passes the Phase 1 tests on battery and the diary identifies at least three situations where routing is preferred, plus situations where mute helps. If the comparison shows little benefit, revisit fit, gain and routing before designing a frame.

## Phase 3 — Move the acoustics into glasses

- Fit the mics and output to inexpensive donor frames with the neck pod still attached. Use the ordered microphone boards for mock-ups. The ICS-43434 is discontinued. Before laying out a custom mic PCB, qualify an available part for bus timing, sensitivity, phase match and port geometry. [Adafruit discontinuation notice](https://www.adafruit.com/product/6049)
- Compare the frame speaker against the fitted baseline. Check leakage, feedback as a hand approaches the temple, occlusion and comfort. Re-run the bench tests and fitting for the selected output.

### Smart routing in the glasses

1. **Control the routed gain by frequency band.** Mount the reference mic on the right temple and repeat the two-side calibration in the frame. Try the proposed Linkwitz–Riley crossover and measure the recombined response and latency at unity gain. Use the background estimates to attenuate a routed band when persistent left-side noise exceeds right-side noise. Smooth gain changes and use separate thresholds for engaging and releasing attenuation (hysteresis). Keep the final limiter and a selectable fixed-routing mode.
2. **Test own voice and wind.** Check whether speaking makes the controller turn down the next talker's first words. Experiment with holding the gain during detected own speech. Exercise the wind fallback and return to the measured fixed-routing preset if the reference signal becomes unreliable.
3. **Decide whether to enable it.** On the bench, replay the same scenes with fixed and smart routing. Check per-band gain logs, output peaks, latency and dropouts. After fitting, compare words understood with **speech left / noise right**, then **speech right / noise left**. Carry smart routing forward if it reduces the cost of routing left-side noise while preserving the benefit for a left-side talker. Include car and restaurant observations in the diary.

**Move on when** the selected frame passes the audio checks, the cable still works after 1,000 hinge cycles, and two weeks of comparison favor wearing the frame over the earhooks. Record which routing mode advances and the listening results behind that choice.

## Phase 4 — Remove the pod

Prototype the portable DSP on low-power development kits (nRF5340, Alif or Ambiq candidates). Replay the same recorded inputs, agree on output tolerances against the Phase 3 baseline and compare measured current with the mics, driver and radio active. Select the chip before committing to a rigid-flex layout.

Budget energy at the battery. Two hypothetical 120 mAh cells at 3.7 V hold about 0.89 Wh nominal, or 63 mW average over 14 h *before* losses and reserve. Measure usable energy and full-system draw. Design cell protection, charging, short-circuit protection, hinge strain relief and skin-contact temperature checks around the chosen pack. Verify charging and single-fault behavior off-head before wear.

**Move on when** an assembled frame lasts ≥14 h on a representative workload, weighs ≤55 g including lenses and batteries, charges in its cradle, matches the replay baseline and passes the bench and fitting checks.

## Phase 5 — Validate repeatability

Build three units from one tagged revision. Repeat output, latency, fault, runtime, heat and sweat/splash checks on each. Document the range, failures and repairs. Have an audiologist assess real-ear output and speech in noise. Include a commercial CROS comparison if one is available during fitting.

Invite 3–5 builders to attempt **bench replication** from the public files and record where instructions or results diverge. Before recruiting anyone for a wear study, obtain qualified clinical and regulatory review of the protocol, consent and applicable U.S. human-subject/IDE requirements. Keep logs opt-in. Use the study's defined outcomes to report what was observed. [FDA investigational device study guidance](https://www.fda.gov/medical-devices/investigational-device-exemption-ide/faqs-about-investigational-device-exemption)

**Move on when** all three units meet the applicable targets, at least three builders reproduce the bench procedure, and the repository documents the tested configurations, limitations and unresolved issues.

## Phase 6 — Release the reference design

Tag the tested firmware, editable PCB and frame files, BOM with qualified substitutions, build instructions, licenses, calibration procedure and example measurements. Use the measurements and independent builds as demonstrations for the planned video series.

Obtain the planned written outside-activity approval from Booz and keep employer resources and IP separate throughout the project. Treat selling finished glasses as a separate decision. Before distribution or medical claims, get advice on the intended use, market, applicable device classification, quality and radio requirements. U.S. OTC hearing aids are intended for adults with perceived mild-to-moderate hearing loss. Confirm the pathway for this particular design and obtain the separate outside-activity approval contemplated for sales. [FDA hearing aid categories](https://www.fda.gov/hearing-aids)
