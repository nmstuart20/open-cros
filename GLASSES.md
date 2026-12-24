# Glasses plan: five microphones, a camera and our own network

December 24, 2026. This is now the priority. It replaces the order of work in [PLAN.md](PLAN.md), but not its output limits or its self-fit steps, which still apply here.

**Goal:** wear and test our own algorithm in a pair of glasses as soon as possible, then move everything into the frame.

**Approach:** build it twice. In the first wearable, the frame holds only the microphones and the speaker, and a thin cable leads to a development kit in a pouch. That needs no custom circuit board. The second puts the same chip family into the arms.

Labels: **confirmed** means read in a datasheet or listing, **assumed** means not checked yet.

## The design

| Part | Choice | Status |
|---|---|---|
| Frame | wearIQ Pro Gen 2, listed at about 30 g with a 120 mAh battery | Space inside the arms not measured yet |
| Ear | Microphones on both sides, sound only at the right ear, as in PLAN.md | Decided |
| Microphones | Five digital (PDM) ones on a shared clock | Layout tested in simulation only |
| Chip | Alif Ensemble E4 | 8 PDM inputs, camera input and image processor confirmed |
| First board | Alif DK-E8 kit, made for developing E4, E6 and E8 designs | $249 at Mouser when checked; stock not certain |
| Camera | Space reserved, added once the audio works | Module not chosen |

### Where the microphones go

These are the positions in our simulation. Staying close to them means that its results, and B6's training, still apply.

| Microphone | Position |
|---|---|
| Left front, right front | Outside of each arm, just behind the hinge, about 29 mm behind the front of the frame |
| Left rear, right rear | Same arm, about 60 mm behind the front of the frame |
| Center | Middle of the frame, above the nose |

In simulation, going from two to five microphones raised the word measure by 0.092 with an ideal beamformer, and by 0.028 with an ideal filter after it. Those are ceilings, because both know what is speech and what is noise. If one microphone has to go, keep the center one.

### Why the E4

| | Alif E4 | STM32N6 (fallback) |
|---|---|---|
| Neural network speed | up to 450 billion operations a second, over three units | 600 billion |
| Memory on the chip | 9.75 MB working memory, 5.5 MB permanent | 4.2 MB working memory, needs external permanent memory |
| Microphone inputs | 8 PDM | 6 filters in its main microphone block |
| Supply | Kit sold by Mouser and DigiKey; price and stock of the bare chip not checked | In full production, kit about $185 to $225 |

Speed doesn't decide this. B6 needs about 27 million multiplications a second, well under 1% of what either chip can do. The E4 wins on memory: its permanent memory would hold a network 20 to 50 times the size of B6 without another chip.

**What will limit the network** is battery, heat and delay. A 120 mAh battery holds about 0.44 Wh:

| Average power | Running time, before losses |
|---|---|
| 300 mW | 1.5 hours |
| 100 mW | 4.4 hours |
| 60 mW | 7.4 hours |

We have no power measurement for our own workload yet. Step 2 gets one.

## Step 1: Open the glasses

Before opening them:

1. Weigh them, and photograph every side.
2. Check that they charge and play sound.

Then open one arm, slowly. **Don't pry near the battery, bend it or heat it.** Disconnect it before you touch anything else.

Write down:

- [ ] Inside length, height and depth of each arm, and of the frame above the nose
- [ ] Where the battery or batteries are, with their size and printed capacity
- [ ] Which wires cross each hinge, and how much room is left there
- [ ] Speaker size and resistance, and where its sound comes out
- [ ] Where the original microphone is
- [ ] Whether the arms close again without glue

**Go on if** the center and both hinges have a path for thin wires. If they don't, run the wires along the outside for the first version. Consider buying a second pair, so that one stays intact for comparison.

## Step 2: Get the kit working on the desk

Order first:

| Item | Price when checked |
|---|---|
| Alif DK-E8 kit | $249 |
| Eight Adafruit PDM microphone boards (3492), five plus spares | $4.95 each |
| Thin flexible wire, connectors, a USB power bank | not priced |
| miniDSP EARS, already in PLAN.md, to measure loudness | $299 |

The Adafruit boards are 14 × 12.8 mm. They're fine on the desk and on the outside of a frame, but too big to hide in it.

Work in this order:

1. **One microphone to the audio jack.** Check the voltage of each kit pin before connecting anything.
2. **Five microphones at once.** Two share a data line, so five need three data lines. Record a clap and check that all five stay lined up over an hour.
3. **B6 on the kit's main processor.** It uses only the two front microphones and is already plain Rust without an operating system. Its output must match the simulator's.
4. **Measure** the delay from microphone to speaker, the processor load and the power. The kit has places to measure the chip's current.
5. **A network on the neural units.** Do this with whatever B7 becomes.

**Go on if** B6 runs without dropouts for an hour, and the whole delay is at most 5 ms.

## Step 3: First wearable

Put the five microphones and the right speaker on the frame, with one cable to the pouch.

- **Cable:** one clock, three data lines, power and ground, plus two wires for the speaker: eight wires, if all microphones can share one clock pin (assumed). Fast clock signals suffer in long cables, and the bench rig already had trouble with this. Keep the cable short, and test it at full length before building it in.
- **Strain relief:** fix the cable behind the ear, so that a tug doesn't reach the wires.
- **A mute switch** you can reach without looking.

**Before it goes on your ear, all of these must pass:**

- [ ] The output stays at or below 85 dB SPL peak with the limiter on, and 90 dB with it off, measured on EARS as in PLAN.md
- [ ] It starts muted, and goes back to mute after a crash, a reset or a pulled cable
- [ ] No whistling at the highest gain, also with a hand cupped over the speaker
- [ ] Nothing that touches skin gets warm, and all batteries stay in the pouch

**Whistling is the biggest unknown.** The speaker sits near the right microphones, and B6 can amplify by up to 12 dB. Our simulator has no path from the speaker back to the microphones. Measure that path in this step. If it whistles, lower the gain first, then add feedback cancellation and put the path into the simulator.

**Then use it:**

1. Do the self-fit in PLAN.md, starting from the lowest volume.
2. Record all five microphones in real places: a quiet room, a café, a car, a busy table. Ask people before you record them.
3. Compare no device, B6 and B7 without knowing which is on.

The recordings also give us what the simulator lacks: real rooms, your head and these microphones.

## Step 4: Train for five microphones

- The simulator and the program interface pass only two microphones today. Extend both to five.
- Raise the size limits for weights, now 128 KiB, to fit the E4. Decide the new number after the power measurement in step 2.
- Use what B7 teaches us about training, then train the five-microphone version.
- Measure how these microphones pick up sound from each direction, and train on that. The current data comes from other glasses and is for non-commercial use only.

## Step 5: Everything inside the frame

Start only when step 3 is something you want to keep wearing.

- **Board:** the E4, power supply, charger, amplifier and radio on a narrow board in one arm, battery in the other. The left speaker isn't needed, which frees up space.
- **Manufacturing:** the E4's connections are 0.4 or 0.5 mm apart, so have the board assembled by a service.
- **Microphones:** bare parts on thin flexible circuits, with a sealed sound path to a small hole.
- **Battery:** protection against overcharge, short circuit and heat, checked off the head before wearing.
- **Targets from PLAN.md:** at most 55 g, and 14 hours. With one 120 mAh battery, 14 hours would allow only about 30 mW on average, so expect to need more battery or accept less time.

## Step 6: Camera

The camera waits because nothing we have built uses it yet, and it costs power, space and wires. Reserve room for it in the frame now. The likely use is seeing who is talking, which could tell the network which voice to follow. Decide that before choosing a module, because it sets the resolution, the field of view and the power.

People around you should be able to see when it's on.

## Open questions

1. How much space is there inside the arms? (step 1)
2. What does the bare E4 cost, and can we buy a few?
3. How much power does the whole system draw with B6? (step 2)
4. Can all five microphones share one clock pin on the kit?
5. How strong is the path from the speaker back to the microphones? (step 3)
6. What should the camera be used for? (step 6)

## Sources

- [wearIQ Pro Gen 2 at Walmart](https://www.walmart.com/ip/weariQ-Wireless-Smart-Glasses-Lightweight-30g-Open-Ear-Audio-Music-Hands-Free-Calls/18887000225)
- [Alif E4 datasheet](https://alifsemi.com/download/ADTS0015), [DK-E8 kit](https://alifsemi.com/support/kits/ensemble-e8devkit/), [its user guide](https://alifsemi.com/download/AUGD0023), and [at Mouser](https://hr.mouser.com/en/new/alif-semiconductor/alif-semi-dk-8-ensemble-e8-development-kit/)
- [STM32N6 datasheet](https://www.st.com/resource/en/datasheet/stm32n657a0.pdf)
- [Adafruit PDM microphone](https://www.adafruit.com/products/3492)
- Microphone comparison: `python/mic_layouts.py` on the local branch `mic-comparison`
- Limits, scoring and B6: [open_cros_lab/SPEC.md](open_cros_lab/SPEC.md)
