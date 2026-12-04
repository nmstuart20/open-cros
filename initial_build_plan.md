# Open-source CROS glasses: build plan

Dec 3, 2026 · @Nick Stuart

Build the processing on a Teensy bench rig first, wear it daily as a neck-pod second, then move it into glasses on your own low-power board. Phases 1–2 cost about $865 (about $510 on the budget measurement path) and take roughly 3–4 months at 5–8 hours a week. Every phase ends at a measured gate, not a date.

## Roadmap

&#91;embedded content: build roadmap · 6 phases, 6 exit gates\]

Phases 1–2 use off-the-shelf parts. The glasses only run on your own hardware in Phase 4, once the processing has been proven.

## Ground rules and design targets

Every phase is judged against the same numbers, and the safety rules apply from the first power-up.

| Target | Value | Why |
| --- | --- | --- |
| Mic-to-ear latency | ≤ 3 ms, lower is better | [Comb filtering is most noticeable around 1–2 ms](https://pmc.ncbi.nlm.nih.gov/articles/PMC8248715) and [echo starts near 7 ms](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/12621615) for other people's voices |
| Max output, hardware cap | ≤ 90 dB SPL at full scale, on an ear simulator | It plays into your only hearing ear |
| Firmware limiter | ≤ 85 dB SPL | A second layer under the hardware cap |
| Fit on the good ear | Open, never sealed | Keeps your natural hearing and avoids own-voice boom |
| Routed band | Mostly above \~1 kHz | The head blocks highs from the deaf side; lows already wrap around |
| Failure state | Silence | Fade-in at boot; a watchdog mutes the output |
| Final battery life | ≥ 14 h | A full waking day |
| Final weight | ≤ 55 g | Meta's Oakley HSTN weighs [53 g](https://www.androidcentral.com/gaming/virtual-reality/oakley-meta-hstn-smart-glasses-review) |

Rules from day one:

- Build the hardware volume cap and measure it before the device ever touches your ear.
- Keep a mute button within reach on every prototype.
- Treat 90 and 85 dB SPL as conservative starting points, and confirm them with your audiologist.
- Get written approval from Booz for this as an outside activity. It isn't defense work, but with a clearance, disclosure is worth it.
- Film from the start: the measurement plots are the episodes.

## Phase 1: Bench prototype (4–6 weeks)

Goal: sound from two deaf-side mics reaches your right ear through a Teensy, with a measured latency and a verified volume cap. You wear it only while seated at the bench, tethered to the laptop.

### Shopping list

| Item | Qty | Each | Where | Why |
| --- | --- | --- | --- | --- |
| Teensy 4.1 with headers (DEV-16996) | 2 | $35.95 | [SparkFun](https://www.sparkfun.com/teensy-4-1-headers.html) | 600 MHz Cortex-M7, the same chip family Tympan used. One for the bench, one for Phase 2 |
| Teensy 4.x audio adaptor, Rev D | 1 | $14.40 | [PJRC](https://pjrc.com/store/teensy3_audio.html) | SGTL5000 codec and headphone amp |
| 14-pin female headers | 2 | \~$1.50 | Any electronics shop | Stack the Teensy on the audio board |
| Adafruit ICS-43434 I2S MEMS mic breakout (#6049) | 4 | $8.95 | Adafruit or [DigiKey](https://www.digikey.co.uk/en/products/detail/adafruit-industries-llc/6049/25589349) | The deaf-side pair, plus 2 spares. [±1 dB sensitivity tolerance](https://www.farnell.com/datasheets/2632666.pdf) suits a two-mic array |
| Apple EarPods, 3.5 mm plug | 1 | $19.99 | [Best Buy](https://www.bestbuy.com/site/apple-earpods-with-3-5mm-plug-white/6848136.p) | Unsealed, so your good ear still hears naturally |
| Breadboard and jumper wire kit | 1 | \~$12 | Any | Bench wiring |
| Micro-USB data cable | 1 | \~$5 | Any | Power and programming |
| Resistor assortment | 1 | \~$10 | Any | The output cap and series termination on the I2S lines |
| 3.5 mm stereo extension cable | 1 | \~$6 | Any | Cut and splice the cap resistors inline |
| Tactile button and 10 kΩ pot | 1 each | \~$5 | Any | Mute button and volume knob |
| Glasses mic mount: an old pair or cheap safety glasses, plus a perfboard strip | 1 | \~$10 | Any, or a pair you already own | Holds the two mics on the left temple, sound holes facing out and in a line pointing forward, about 10–15 mm apart. That's where the mics sit in Phase 3 |
| **Measurement (pick one)** |  |  |  |  |
| miniDSP EARS ear simulator (recommended) | 1 | $399.98 | [Parts Express](https://www.parts-express.com/MiniDSP-EARS-Calibrated-USB-Measurement-Test-Jig-for-Headphones-230-3424) | Calibrated SPL and latency at the ear. It checks the volume cap on your only hearing ear, and you'll use it in every phase |
| Dayton iMM-6C + DIY coupler (budget) | 1 | $44.98 | [Parts Express](https://www.parts-express.com/speaker-components/Speaker-Measurement-Design-Tools/measurement-microphones/reviewrating/0to5) | Works, but it's less accurate. Set the cap about 5 dB lower to make up for it |
| Room EQ Wizard (REW), Python with numpy, scipy and sounddevice | — | Free | — | Sweeps, latency and plots |

Total: about $193 for the build, plus $400 (EARS) or $45 (budget) for measurement. It assumes you already own a soldering iron and a multimeter.

Buy the spare Teensy now. [SparkFun is now the sole maker and seller of Teensy](https://www.sparkfun.com/sparkfun-teensy-press-release), and [Adafruit has stopped carrying it](https://www.adafruit.com/product/4622).

### Build steps

1. **Toolchain.** Arduino IDE 2 with Teensyduino, plus the [OpenAudio\_ArduinoLibrary](https://github.com/chipaudette/OpenAudio_ArduinoLibrary) for 32-bit float blocks and the CHAPRO-derived WDRC compressor. Set up one repo with `firmware/`, `bench/` (Python) and `docs/`.
2. **Mic wiring.** Put both ICS-43434s on the Teensy's [second I2S port](https://github-wiki-see.page/m/TeensyUser/doc/wiki/Audio-Example-I2S2-on-Teensy-4.0-or-4.1) (BCLK2 pin 4, LRCLK2 pin 3, data in pin 5; check the pinout card). The two mics [share clock, word select and data](https://learn.adafruit.com/adafruit-i2s-mems-microphone-breakout.md?view=all), with one SEL pin to ground (left) and one to 3.3 V (right). Bring them up on the breadboard with short wires first, then move them to the glasses. On those two boards, solder wire straight to the pads instead of header pins, and measure the hole-to-hole spacing with calipers for the firmware. Keep the cable to the glasses under \~30 cm, put ground between the clock lines, and add 33 Ω series resistors on BCLK and LRCLK at the Teensy end. The audio board keeps the first I2S port for output.
3. **Pass-through.** Use the default 128-sample blocks first, to prove the wiring and channel order.
4. **Cut latency.** Set `AUDIO_BLOCK_SAMPLES` to 16. At 44.1 kHz that's 0.36 ms per block, so [2–3 blocks of buffering](https://applied-ee.github.io/ee-notebook/docs/audio-signal/audio-systems-and-signal-chains/latency-and-throughput/) is about 0.7–1.1 ms before codec and mic filter delay. Watch processor usage and underruns. [One user needed an overclock at 16–32 samples](https://forum.pjrc.com/threads/73324-UNDERRUN-dropout?p=329849), so 32 is the fallback.
5. **Hardware volume cap.** Size a series resistor in the headphone line on the EARS so that full-scale output can't exceed 90 dB SPL. Also clamp the codec's volume register in firmware.
6. **DSP v0 chain.** High-pass at \~150 Hz, then CROS EQ (3–5 biquads that roll off below \~1 kHz), WDRC compression with downward expansion, a no-look-ahead peak limiter at 85 dB SPL, and the output. Fade in at boot, and have a watchdog mute the output.
7. **Settings.** Commands over USB serial. Store settings with a CRC, and load safe defaults on any bad read.
8. **Bench scripts.** Python for latency, output level and mic matching; REW for frequency sweeps.

### Measurements

- **Latency:** put a speaker the same distance from the deaf-side mics and the EARS ear. One recording at the ear catches the direct click and then the processed click, and the gap between them is the device latency.
- **Volume cap:** play a full-scale 1 kHz tone and pink noise with every gain at maximum, and read the SPL on the EARS.
- **Frequency response:** sweep from the speaker with the device on and then off. The difference is what the CROS adds.
- **Mic matching:** sweep both mics side by side and save the gain and phase difference per band as a calibration table for Phase 2.
- **Noise floor:** the hiss level at the ear in a quiet room.
- **Soak test:** one hour of test signal, counting underruns and peak CPU.

### Exit gate

- [ ] Latency ≤ 3 ms, measured on the EARS
- [ ] Full-scale output ≤ 90 dB SPL with the hardware cap; limiter at ≤ 85 dB SPL
- [ ] Boot, a pulled USB cable and a forced crash all end in silence
- [ ] Zero underruns in the 1-hour soak
- [ ] Quiet-room hiss doesn't bother you
- [ ] Seated, you can follow someone talking on your deaf side

Episodes: (1) your story and why open source, (2) parts and first sound, (3) measuring latency and building the volume cap.

## Phase 2: Wearable neck-pod (6–8 weeks)

Goal: wear it in real life every day, with directional mics, phone tuning and logging. The electronics ride in a small pod at the back of your neck, so the cables up to each ear stay under \~30 cm. That matters because I2S isn't meant to run far: [PJRC says to keep its audio wires short](https://pjrc.com/store/blackfriday2021.html). The bench rig from Phase 1 stays intact for measurements.

### Shopping list

| Item | Qty | Each | Where | Why |
| --- | --- | --- | --- | --- |
| Teensy 4.1 | — | — | Spare from Phase 1 | Runs the pod |
| Teensy 4.x audio adaptor, Rev D | 1 | $14.40 | [PJRC](https://pjrc.com/store/teensy3_audio.html) | A second one, so the bench rig stays wired. Its mic input also takes the good-side reference mic |
| Adafruit Bluefruit LE UART Friend (#2479) | 1 | $17.50 | [Adafruit](https://www.adafruit.com/products/2479) | Phone tuning over BLE through the free Bluefruit Connect app; no app to write yet |
| Knowles RAQ-33985-B148 balanced-armature receiver | 2 | $10.41 | [DigiKey](https://www.digikey.com.br/en/products/detail/knowles/RAQ-33985-B148/18677642) | A DIY receiver-in-canal speaker to test against EarPods (49.5 Ω, 20 Hz–20 kHz) |
| Tulip or open hearing-aid domes, 10-pack | 1 | $9.19 | [Newegg (MEDca)](https://www.newegg.com/p/0DG-00FC-000Y8) | Open fit on the DIY receiver |
| Electret capsule, e.g. CUI CMA-4544PF-W | 3 | \~$1 | DigiKey | Good-side reference mic for smart routing (one plus spares) |
| 4-conductor shielded cable, 26–28 AWG | 2 m | \~$10 | Any | Pod to earhook mic links |
| Fine 2-conductor wire or Litz wire, \~34 AWG | 1 spool | \~$10 | Any | The lead to the DIY receiver |
| JST-SH connectors with pre-crimped leads | 1 kit | \~$10 | Any | Detachable ear cables |
| microSD card, 16–32 GB | 1 | \~$8 | Any | Logging on the Teensy 4.1's built-in slot |
| Slim USB power bank, \~5,000 mAh | 1 | \~$20 | Any | Hours of runtime per charge |
| Small enclosure (3D-printed or a small ABS box) | 1 | \~$12 | Print service or Hammond | The neck pod |
| Lanyard or neck pouch | 1 | \~$10 | Any | Holds the pod and power bank |
| miniDSP UMIK-1 calibrated USB mic | 1 | $124.98 | [Parts Express](https://www.parts-express.com/speaker-components/Speaker-Measurement-Design-Tools/measurement-microphones/brand/miniDSP/reviewrating/4to5) | Polar plots of the directional mode and calibrated levels at the mics |

Total: about $270, or about $145 without the UMIK-1. The resistors, button and pot carry over from Phase 1.

### Build steps

1. **Pod hardware.** Put the Teensy, audio board and BLE module in the enclosure. Add 33 Ω series resistors on BCLK and word select at the Teensy end of the mic cable, plus a hardware mute button on the pod.
2. **Earhooks.** On the left, the ICS-43434 pair about 10–12 mm apart, front to back. On the right, the electret on the audio board's mic input and the receiver lead.
3. **DIY receiver.** Mount the Knowles receiver in a small printed or tubed nozzle that takes a tulip dome. Run the hardware cap and limiter checks again on the EARS, because the receiver's sensitivity differs from EarPods.
4. **Directional mics.** Delay-and-subtract with a fractional delay, low-frequency compensation, and Elko–Pong adaptive null steering. Apply the Phase 1 mic calibration table first.
5. **Wind handling.** Low coherence between the two mics flags wind; drop to one omni mic when that happens.
6. **BLE tuning.** A versioned command protocol with a CRC over the UART link, plus presets (quiet, restaurant, car).
7. **Logging.** Write levels, compressor gain, CPU load and events to the SD card once a second.
8. **Smart routing, first pass (stretch).** Estimate the noise floor per band on both sides and turn down CROS bands that are noisier than your good side.

### Daily-wear trial

- Wear it at least 2 hours a day for 14 days. Each day, note the situations (car, restaurant, home) and give each a 1–5 rating.
- Alternate on and off days in the same situations.
- At home, play speech from a speaker on your deaf side with background noise on your good side, and count the words you catch with and without the device.
- Compare EarPods with the DIY receiver for a few days each.

### Exit gate

- [ ] 14 days of at least 2 h/day with no pops, howling or loud transients
- [ ] Polar plots show a clear front-to-back difference in directional mode
- [ ] You can tune it from your phone without the laptop
- [ ] You'd rather wear it than not in at least 3 everyday situations
- [ ] Output chosen for the glasses: receiver with dome, or open-ear speaker

Episodes: (4) directional mics and polar plots, (5) two weeks of wearing it, (6) building a receiver-in-canal by hand.

## Phase 3: Glasses frankenframe (2–3 months)

Goal: the mics and speaker live in a real pair of glasses, while the electronics stay in the neck pod, connected by a thin cable off one temple tip like a sports strap. This is where the smart routing that makes the device better than a commercial CROS gets built.

- **Donor frames.** Buy two pairs of inexpensive Bluetooth audio glasses (roughly $30–60 each). Tear one down for its hollow temples, open-ear speakers and hinge wiring, and keep the other stock for comparison.
- **First custom PCB.** A thin mic board for the left temple with two bare ICS-43434s, each [3.50 × 2.65 mm](https://cdn.sparkfun.com/assets/a/9/c/9/1/DS-000069-ICS-43434-v1.2.pdf), spaced \~10–12 mm apart. Order a few with assembly from JLCPCB or PCBWay. The mics are bottom-ported, so design the sound port and a mesh into the temple.
- **Right temple.** The good-side reference mic, plus whichever output won in Phase 2: an open-ear speaker or a thin lead to a receiver with a dome.
- **Printed temples.** Nylon or resin, shaped around the mic board and cable. Run hinge-cycle tests on the wiring early, since hinges break wires.
- **Smart routing, full version.** Linkwitz–Riley band split, noise-floor tracking per band on both sides, per-band CROS gain with smoothing and hysteresis, own-voice detection, and wind fallback.

Rough cost: $200–400.

### Exit gate

- [ ] Latency and output-cap gates still pass with the frame's speaker or receiver
- [ ] Two weeks of daily wear in which the glasses beat the Phase 2 earhooks for you
- [ ] Logs show smart routing cutting deaf-side noise in the car and in restaurants
- [ ] Hinge wiring survives 1,000 open-close cycles

Episodes: (7) tearing down audio glasses, (8) your first custom PCB, (9) smart routing versus a plain CROS.

## Phase 4: Custom electronics in the temples (4–6 months)

Goal: the neck pod disappears. Everything runs inside the frame on your own board, meets the same specs, and lasts a full day on battery.

- **Why leave the Teensy.** A [forum report puts Teensy 4.x around 100 mA](https://forum.pjrc.com/threads/73376-The-very-last-Teensy-3-5-and-Teensy-3-6-are-available-today-limit-2-per-person) even when clocked down, which temple batteries can't sustain.
- **Power budget (target).** Two \~120 mAh temple cells give 240 mAh. Over 16 hours, that's an average of 15 mA for everything.
- **Chips to evaluate on dev kits.**
  - Nordic nRF5340: BLE built in; Zephyr, or Rust through Embassy.
  - Alif parts with a Cortex-M55 and Helium vector DSP: [Brilliant Labs' Halo glasses run on an Alif B1](https://roadtovr.com/brilliant-labs-halo-smart-glasses-price-release-date/).
  - Ambiq Apollo: ultra-low power.

  Choose on DSP headroom at 16-sample blocks versus measured current draw.
- **Layout.** Left temple: mics, processor and battery. Right temple: the output driver, the second battery and the charge contacts. Digital audio crosses the frame front on a flex circuit through the hinge.
- **Board.** 4-layer rigid-flex; plan for 2–3 spins. Magnetic pogo charging, and BLE for the phone app.
- **Firmware port.** Keep the DSP in a portable core with a host-side harness that replays recorded audio and checks the output against Phase 3 reference recordings. Every port then has to match, not just sound right.

Rough cost: $1,000–2,500 across dev kits, PCB spins and batteries.

### Exit gate

- [ ] At least 14 h of battery on a real day's wear
- [ ] Latency and output-cap gates pass on the custom board
- [ ] Replay harness output matches the Phase 3 references within tolerance
- [ ] Total weight ≤ 55 g
- [ ] Charges in a cradle, with no cable to your neck

Episodes: (10) choosing the chip, (11) the power budget, (12) board bring-up.

## Phase 5: Validation and community beta (2–3 months)

Goal: show that it's safe and useful for people other than you before anything is called finished.

- **Bench, on three units.** Latency, maximum output, frequency response, noise, battery life and heat, plus sweat and splash resistance. Aim for IPX4, the same rating as the [Oakley Meta HSTN](https://www.androidcentral.com/gaming/virtual-reality/oakley-meta-hstn-smart-glasses-review).
- **Audiologist.** A real-ear measurement of the output with the glasses on, and speech-in-noise testing with and without them. If you trial a commercial CROS during your workup, compare against it.
- **Community beta.** 3–5 builders from r/MonoHearing assemble from the open files. Give them written safety limits, sell nothing, and collect logs only with opt-in.
- **Docs.** Build guide, parts list, safety section and known limits.

### Exit gate

- [ ] All design targets met on three units
- [ ] An audiologist has reviewed the real-ear output and the volume cap
- [ ] At least 3 beta builders wear it for 2 weeks with no safety events
- [ ] Known-issues list published

Episodes: (13) the audiologist visit, (14) community builds.

## Phase 6: Finished product

Goal: choose how the glasses leave your workbench. Release the open-source version first; decide on selling only after Phase 5 data is in.

| Path | What you ship | Regulation | Fits a day job? |
| --- | --- | --- | --- |
| A. Open-source reference design (recommended first) | Hardware files, firmware, build guide, parts list, the video series | No device sales; label it clearly as a research and education project | Yes |
| B. Product | Finished glasses through your LLC | Likely a prescription hearing aid (see below), plus FCC for the radio | Hard without help |

If you ever pursue path B:

- FDA lists the [wireless air-conduction hearing aid](https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfPCD/classification.cfm?id=OSM) as Class II and exempt from 510(k), but not exempt from manufacturing quality-system rules.
- Its [special controls](https://codes.findlaw.com/cfr/title-21-food-and-drugs/cfr-sect-21-874-3305/) cover EMC and RF exposure testing, data validating the wireless functions, and matching warnings in the labeling.
- The [over-the-counter category](https://www.federalregister.gov/documents/2022/08/17/2022-17230/medical-devices-ear-nose-and-throat-devices-establishing-over-the-counter-hearing-aids) is for adults with perceived mild-to-moderate loss, and a CROS for an unaidable ear doesn't fit that description. The prescription code is the likelier route.
- Get separate Booz approval for selling, and keep the design clean of anything from your day job.
- I'm not a regulatory lawyer. Talk to a regulatory consultant before you take a single order.

Episodes: (15) the finished glasses, (16) what's next.

## Budget and timeline

Through Phase 5 this runs about 10–15 months and $1,900–4,800, at 5–8 hours a week before video editing. Phases 1–2 are priced from the shopping lists; later phases are rough ranges.

| Phase | Duration | Cost | Exit gate |
| --- | --- | --- | --- |
| 1. Bench prototype | 4–6 weeks | $238 budget / $593 with EARS | ≤ 3 ms, output capped at ≤ 90 dB SPL |
| 2. Wearable neck-pod | 6–8 weeks | $145 / $270 with UMIK-1 | 14 days of daily wear |
| 3. Glasses frankenframe | 2–3 months | $200–400 | Beats the neck-pod in daily use |
| 4. Custom electronics | 4–6 months | $1,000–2,500 | 14 h battery, same specs, ≤ 55 g |
| 5. Validation and beta | 2–3 months | $300–1,000, plus audiologist visits | Targets met on three units, beta with no safety events |
| 6. Finished product | Open-ended | Depends on path | Release path decided |

## Risks and open questions

The biggest risks are safety to your only hearing ear and your own time; the technical risks each have a fallback.

| Risk | Why it matters | Mitigation |
| --- | --- | --- |
| Output too loud | It plays into your only hearing ear | Hardware cap, limiter, mute button and an open fit; re-measure after every hardware change; audiologist review |
| Teensy supply | SparkFun is the only source and Adafruit has dropped it | Buy the spare now; keep the DSP portable, since Phase 4 leaves Teensy anyway |
| I2S over cables | Clock edges degrade on long wires | Cables ≤ 30 cm, 33 Ω series resistors, shielded cable |
| Mic and codec timing | The mics and the codec sit on separate I2S ports | Both are clocked by the Teensy; measure the fixed offset in Phase 1 and correct it |
| Latency creep | Every feature adds delay | No FFT on the main path; measure latency on every release |
| Hinge wiring | Hinges break wires | A flex circuit through the hinge; cycle-test early |
| Your time | Job, family, side work, and video editing doubling the hours | One gate per phase; film and edit in batches |
| Your own need changes | A cochlear implant on your deaf side would end your personal need for a CROS | The build and the series can continue for others, and the hardware becomes a research platform |
| Day-job conflict | You hold a clearance and sign IP agreements | Booz outside-activity approval; nothing from work goes in |

Open questions:

- Receiver with a dome or an open-ear speaker for the glasses? Decided by the end of Phase 2.
- Which low-power chip? Decided in Phase 4 on measured current.
- Is the Bluefruit app enough, or does it need a custom phone app? Revisit in Phase 4.

## Sources

Prices were checked on the date at the top. They change, so confirm them before ordering.

- Parts: [Teensy 4.1 with headers (SparkFun)](https://www.sparkfun.com/teensy-4-1-headers.html) · [Teensy audio adaptor (PJRC)](https://pjrc.com/store/teensy3_audio.html) · [ICS-43434 breakout (DigiKey)](https://www.digikey.co.uk/en/products/detail/adafruit-industries-llc/6049/25589349) · [Apple EarPods (Best Buy)](https://www.bestbuy.com/site/apple-earpods-with-3-5mm-plug-white/6848136.p) · [Bluefruit LE UART Friend (Adafruit)](https://www.adafruit.com/products/2479) · [Knowles RAQ-33985-B148 (DigiKey)](https://www.digikey.com.br/en/products/detail/knowles/RAQ-33985-B148/18677642) · [MEDca tulip domes (Newegg)](https://www.newegg.com/p/0DG-00FC-000Y8)
- Measurement: [miniDSP EARS (Parts Express)](https://www.parts-express.com/MiniDSP-EARS-Calibrated-USB-Measurement-Test-Jig-for-Headphones-230-3424) · [UMIK-1 (Parts Express)](https://www.parts-express.com/speaker-components/Speaker-Measurement-Design-Tools/measurement-microphones/brand/miniDSP/reviewrating/4to5) · [Dayton iMM-6C (Parts Express)](https://www.parts-express.com/speaker-components/Speaker-Measurement-Design-Tools/measurement-microphones/reviewrating/0to5)
- Teensy supply: [SparkFun sole-manufacturer announcement](https://www.sparkfun.com/sparkfun-teensy-press-release) · [Adafruit Teensy 4.1 page](https://www.adafruit.com/product/4622)
- Technical: [ICS-43434 datasheet](https://www.farnell.com/datasheets/2632666.pdf) · [Adafruit I2S mic guide](https://learn.adafruit.com/adafruit-i2s-mems-microphone-breakout.md?view=all) · [Teensy second I2S port example](https://github-wiki-see.page/m/TeensyUser/doc/wiki/Audio-Example-I2S2-on-Teensy-4.0-or-4.1) · [Teensy audio block size](https://github-wiki-see.page/m/TeensyUser/doc/wiki/Audio-Library-internals) · [Block-size latency](https://applied-ee.github.io/ee-notebook/docs/audio-signal/audio-systems-and-signal-chains/latency-and-throughput/) · [OpenAudio library](https://github.com/chipaudette/OpenAudio_ArduinoLibrary)
- Hearing: [Delay and comb filtering](https://pmc.ncbi.nlm.nih.gov/articles/PMC8248715) · [Echo thresholds](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/12621615)
- Regulation: [FDA product code OSM](https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfPCD/classification.cfm?id=OSM) · [21 CFR 874.3305](https://codes.findlaw.com/cfr/title-21-food-and-drugs/cfr-sect-21-874-3305/) · [OTC hearing aid rule](https://www.federalregister.gov/documents/2022/08/17/2022-17230/medical-devices-ear-nose-and-throat-devices-establishing-over-the-counter-hearing-aids)
