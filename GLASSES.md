# Glasses plan: five microphones, a camera and our own network

December 24, 2026. This is the current plan for the glasses. Status: [PROGRESS.md](PROGRESS.md). Limits and checks before wearing: [docs/safety.md](docs/safety.md). The algorithms are developed in [open_cros_lab](open_cros_lab/README.md).

**Goal:** wear and test our own algorithm in a pair of glasses as soon as possible, then move everything into the frame.

**Approach:** build it twice. In the first wearable, the five microphones and the speaker are inside the frame, and a thin cable leads to a development kit in a pouch. That needs no custom circuit board. The second puts the same chip family into the arms.

Labels: **confirmed** means read in a datasheet or listing, **assumed** means not checked yet.

## The design

| Part | Choice | Status |
|---|---|---|
| Frame | wearIQ Pro Gen 2 (model M04), listed at about 30 g with a 120 mAh battery | Sizes estimated from FCC photos, not measured yet |
| Ear | Microphones on both sides, sound only at the right ear, which stays open | Decided |
| Microphones | Five Infineon IM72D128 (digital, PDM) on flexible boards, inside the frame, on a shared clock | Layout tested in simulation only; fit not checked |
| Chip | Alif Ensemble E4 | 8 PDM inputs, camera input and image processor confirmed |
| First board | Alif DK-E8 kit, made for developing E4, E6 and E8 designs | $249 at Mouser when checked; stock not certain |
| Power | A USB power bank in the pouch. The original battery comes out | Decided for the first version |
| Camera | Space reserved, added once the audio works | Module not chosen |

### Where the microphones go

These are the positions in our simulation. Staying close to them means that its results, and B6's training, still apply.

| Microphone | Position |
|---|---|
| Left front, right front | Inside each arm, just behind the hinge, about 29 mm behind the front of the frame, with a hole to the outside |
| Left rear, right rear | Same arm, about 60 mm behind the front of the frame |
| Center | Inside the frame, above the nose, facing forward |

The right rear one would sit about 15 mm from the speaker's section, by the photos. If it whistles, move it forward.

The simulation has them on the outside surface. Holes and thin channels change the sound a little, so measure the real ones (step 4).

In simulation, going from two to five microphones raised the word measure by 0.092 with an ideal beamformer, and by 0.028 with an ideal filter after it. Those are ceilings, because both know what is speech and what is noise. If one microphone has to go, keep the center one.

### Why the E4

| | Alif E4 | STM32N6 (fallback) |
|---|---|---|
| Neural network speed | up to 450 billion operations a second, over three units | 600 billion |
| Memory on the chip | 9.75 MB working memory, 5.5 MB permanent | 4.2 MB working memory, needs external permanent memory |
| Microphone inputs | 8 PDM | 6 filters in its main microphone block |
| Supply | Kit sold by Mouser and DigiKey; price and stock of the bare chip not checked | In full production, kit about $185 to $225 |

Speed of the neural units doesn't decide this. B6 needs about 27 million multiplications a second, well under 1% of what either chip can do. The E4 wins on memory: its permanent memory would hold a network 20 to 50 times the size of B6 without another chip.

**The main processor is slower than the Teensy's:** 400 MHz against 600. On an emulated processor of the same kind, B8 needs about 258,000 instructions per millisecond, without its network, which runs on a neural unit. There are 400,000 cycles, and some instructions take two. So it may fit, but not with much to spare, and has to be measured (step 2).

**What will limit the network** is battery, heat and delay. A 120 mAh battery holds about 0.44 Wh:

| Average power | Running time, before losses |
|---|---|
| 300 mW | 1.5 hours |
| 100 mW | 4.4 hours |
| 60 mW | 7.4 hours |

We have no power measurement for our own workload yet. Step 2 gets one.

## Step 1: Open the glasses

What the photos in the FCC filing (2A5HP-M04) show. Sizes are estimates:

| | Right arm (USB port, button) | Left arm |
|---|---|---|
| Front section, about 45 × 10 mm | Circuit board with one microphone near the hinge | Battery, 120 mAh, about 41 × 8 × 4.5 mm, looks glued in |
| Rear section | Speaker, about 8 × 15 mm | Same speaker |

- The arms are about 5.5 to 6 mm thick outside, so probably 4.5 to 5 mm deep inside.
- One side panel covers each arm. It looks glued. The hinge screws are on the underside.
- A thin cable runs from arm to arm along the top of the frame, under a strip that also looks glued.
- A small hole under each arm, about 50 mm behind the hinge, is probably the sound outlet.

Work in this order:

1. Weigh the glasses, and photograph every side. Drain the battery by playing music, then switch them off and unplug them.
2. **Open the right arm first.** It has no battery in it, but its speaker is the one we keep. Start at the rear end of the side panel, push a thin plastic pick in 1 to 2 mm at most, and slide it toward the hinge.
3. Unplug the cable from the board, by the plug and not the wires. That should cut off the battery. Tape over the plug.
4. Open the left arm, and photograph it **before** lifting the battery. Don't pry against the battery, bend it or heat it.
5. If the battery comes out undamaged, tape over each wire end separately and store it away from anything that burns. If it is bent, punctured or swollen, take it to a battery recycling point.

Write down:

- [ ] Inside length, height and depth of each arm, and of the frame above the nose
- [ ] Which wires cross each hinge, and how much room is left there
- [ ] Speaker size and resistance, and where its sound comes out
- [ ] Where the original microphone is
- [ ] Whether the arms close again without glue

**Go on if** the center and both hinges have a path for thin wires, and the microphone boards fit. The center is the least certain place. Consider buying a second pair, so that one stays intact for comparison.

## Step 2: Get the kit working on the desk

Order first:

| Item | Price when checked |
|---|---|
| Alif DK-E8 kit | $249 |
| Two Infineon KIT_IM72D128V01_FLEX kits: five microphones each, so five are spare | about $80 each |
| Two Adafruit PDM microphone boards (3492), for first tests on the desk | $4.95 each |
| Thin flexible wire, connectors, thin foam tape | not priced |
| USB power bank that stays on at low current. An ordinary one may switch itself off | not priced |
| miniDSP EARS, to measure loudness. Needed before the first wear | $299 |

The Infineon flexible boards are 25 × 4.5 mm, with a 4 × 3 × 1.2 mm microphone. Wires can be soldered straight onto them. The Adafruit boards are 14 × 12.8 mm, too wide for the arms, so they're only for the desk.

The program for all of these steps is written, and tested on an emulated processor. How to build it, wire it and go through the steps: [firmware](open_cros_lab/firmware/README.md).

Work in this order:

1. **One microphone to the audio jack.** Check the voltage of each kit pin before connecting anything.
2. **Five microphones at once.** Two share a data line, so five need three data lines. Record a clap and check that all five stay lined up over an hour.
3. **B6 on the kit's main processor.** It uses only the two front microphones and is already plain Rust without an operating system. Its output must match the simulator's.
4. **Measure** the delay from microphone to speaker, the processor load and the power. The kit has places to measure the chip's current.
5. **A network on the neural units.** Do this with B8. Its network is already converted, and Arm's compiler estimates 0.7 to 1.0 ms for each step of 4 ms ([SPEC §6.5](open_cros_lab/SPEC.md#65-the-network-on-a-neural-unit)). Compare its output with the simulator's, and measure the real time and power.

**Go on if** B6 runs without dropouts for an hour, and the whole delay is at most 5 ms.

## Step 3: First wearable

Put the five microphones inside the frame and keep the right speaker, with one cable to the pouch.

- **Make room:** take out the original board and the battery. The kit replaces the board, and power comes from the pouch.
- **Arms:** the front and rear microphones go in the front section of each arm, about 31 mm apart, as in the simulation. The two flexible boards have to overlap.
- **Center:** under the strip above the nose. If the board doesn't fit there, have a smaller one made for that position, and start with the other four.
- **Sound holes:** each microphone needs a hole of about 1 mm to the outside, lined up with its own and sealed all around with thin foam tape. Without the seal it also hears the speaker and the inside of the arm. The right front one may be able to use the original microphone's hole.
- **Test before closing:** record all five with the arms open, then again after sealing.
- **Cable:** one clock, three data lines, power and ground, plus two wires for the speaker: eight wires, if all microphones can share one clock pin (assumed). Fast clock signals suffer in long cables, and the bench rig already had trouble with this. The opening for the USB port may be a way out for it. Keep the cable short, and test it at full length before building it in.
- **Strain relief:** fix the cable behind the ear, so that a tug doesn't reach the wires.
- **A mute switch** you can reach without looking.

**Before it goes on your ear,** every check in [docs/safety.md](docs/safety.md) must pass. The ones that decide this step:

- [ ] The output stays at or below 85 dB SPL peak with the limiter on, and 90 dB with it off, measured on EARS
- [ ] It starts muted, and goes back to mute after a crash, a reset or a pulled cable
- [ ] No whistling at the highest gain, also with a hand cupped over the speaker
- [ ] Nothing that touches skin gets warm, and all batteries stay in the pouch

**Whistling is the biggest unknown.** The speaker sits near the right microphones, and B6 can amplify by up to 12 dB. On the path the simulator assumes, B6 and B7 both whistle, by 4 to 9 dB, and are then worse than no device. B8 was trained with that path and has 7 to 9 dB to spare, which a hand near the ear may use up. The path is a guess from photos, so measure the real one in this step:

1. Play a sweep through the speaker with the glasses on, once as they are and once with a hand cupped over the arm.
2. Record all five microphones, and the sound at the ear with EARS.
3. For each microphone, work out its response for an impulse of 1 at the ear, and put them in a file like `open_cros_lab/assets/feedback_placeholder.json` with `"measured": true` ([SPEC §5.4](open_cros_lab/SPEC.md#54-from-the-speaker-back-to-the-microphones)).
4. `crosim gate --feedback FILE` then rejects every program that would whistle.

If it still whistles, lower the gain first, then add feedback cancellation.

**Then use it:**

1. Do the [self-fit](docs/safety.md#self-fit), starting from the lowest volume.
2. Record all five microphones in real places: a quiet room, a café, a car, a busy table. Ask people before you record them.
3. Compare no device, B6 and the newest network without knowing which is on.

The recordings also give us what the simulator lacks: real rooms, your head and these microphones.

## Step 4: Train for five microphones

- The simulator, the program interface and training handle five microphones since December 25. The first network trained with them, B8, beats the best one with two ([SPEC, M5g](open_cros_lab/SPEC.md#12-milestones)).
- Measure how these microphones pick up sound from each direction, and train on that. The current data comes from other glasses and is for non-commercial use only.

## Step 5: Everything inside the frame

Start only when step 3 is something you want to keep wearing.

A [draft schematic plan](docs/glasses-board.md) is being prepared ahead of time: block diagram, candidate parts, and what has to wait for the kit. It includes the radio, the camera and USB data.

- **Board:** the E4, power supply, charger, amplifier and radio on a narrow board in one arm, battery in the other. The left speaker isn't needed, which frees up space.
- **Manufacturing:** the E4's connections are 0.4 or 0.5 mm apart, so have the board assembled by a service.
- **Microphones:** bare parts on thin flexible circuits, with a sealed sound path to a small hole.
- **Battery:** protection against overcharge, short circuit and heat, checked off the head before wearing.
- **Targets:** at most 55 g, and 14 hours. With one 120 mAh battery, 14 hours would allow only about 30 mW on average, so expect to need more battery or accept less time.

## Step 6: Camera

The first wearable has no camera, because nothing we have built uses one yet, and it costs power, space and wires. The first board inside the frame does have one ([plan](docs/glasses-board.md#camera)). The likely use is seeing who is talking, which could tell the network which voice to follow. Decide that before choosing a module, because it sets the resolution, the field of view and the power.

People around you should be able to see when it's on.

## Before others wear or build it

A second wearer, a release or a sale each needs more than this plan: see phases 5 and 6 of the [first plan](docs/archive/PLAN.md).

## Open questions

1. How much space is there inside the arms? (step 1)
2. What does the bare E4 cost, and can we buy a few?
3. How much power does the whole system draw with B6? (step 2)
4. Can all five microphones share one clock pin on the kit?
5. How strong is the path from the speaker back to the microphones? (step 3)
6. What should the camera be used for? (step 6)
7. Does B6 fit on the kit's main processor? (step 2)

## Sources

- [wearIQ Pro Gen 2 at Walmart](https://www.walmart.com/ip/weariQ-Wireless-Smart-Glasses-Lightweight-30g-Open-Ear-Audio-Music-Hands-Free-Calls/18887000225)
- [Alif E4 datasheet](https://alifsemi.com/download/ADTS0015), [DK-E8 kit](https://alifsemi.com/support/kits/ensemble-e8devkit/), [its user guide](https://alifsemi.com/download/AUGD0023), and [at Mouser](https://hr.mouser.com/en/new/alif-semiconductor/alif-semi-dk-8-ensemble-e8-development-kit/)
- [STM32N6 datasheet](https://www.st.com/resource/en/datasheet/stm32n657a0.pdf)
- [Infineon microphone kit](https://www.infineon.com/cms/en/product/evaluation-boards/kit_im72d128v01_flex/), [its description](https://www.farnell.com/datasheets/3812093.pdf) and [the microphone's datasheet](https://www.infineon.com/assets/row/public/documents/24/49/infineon-im72d128-datasheet-en.pdf)
- [FCC filing for the glasses](https://fccid.io/2A5HP-M04)
- [Adafruit PDM microphone](https://www.adafruit.com/products/3492)
- Microphone comparison: `python/mic_layouts.py` on the branch `mic-comparison`
- Limits, scoring and B6: [open_cros_lab/SPEC.md](open_cros_lab/SPEC.md)
