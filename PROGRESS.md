# Progress

Status of both tracks. Update this file when a step is finished, a part arrives, or a decision
changes the plan.

## Now (December 25, 2026)

**Focus:** rebuild a cheap pair of glasses, and use the simulator to develop the algorithms that
will run on them. Everything else is paused.

### Glasses

| Step in [GLASSES.md](GLASSES.md) | Status |
| --- | --- |
| 1. Open the glasses | **In progress.** The glasses are here, turn on and play sound. Not opened yet. FCC photos studied |
| 2. Get the kit working on the desk | Waiting for parts. **The program is written** ([firmware](open_cros_lab/firmware/README.md)), and has only run on an emulated processor |
| 3. First wearable | Not started |
| 4. Train for five microphones | Works in simulation (B8). Our own microphones are not measured yet |
| 5. Everything inside the frame | Not started |
| 6. Camera | Not started, use not decided |

Parts:

| Part | Status |
| --- | --- |
| wearIQ Pro Gen 2 glasses (model M04) | Here |
| Alif DK-E8 kit | To order, or ordered. Not confirmed |
| Infineon flexible microphone boards | To order, or ordered. Not confirmed |
| miniDSP EARS, to measure loudness | Not bought. **Needed before the first wear** |

### Algorithms

| What | Status |
| --- | --- |
| B8, a network with five microphones | **The best so far.** An independent speech recognizer (Parakeet) gets 58% of the words right, against 49% with B7, 44% with B6 and 28% with no device |
| B6 and B7, networks with two microphones | Done. Both whistle on the assumed path from the speaker back to the microphones, by 4 to 9 dB. B8 doesn't |
| Evolution around B6 | Paused. 140 iterations found nothing better |
| Scoring | Counts words as well as HASPI since December 24 |
| B8 on the chip's neural units | **Converted, not run yet.** It sounds the same in simulation, and takes about a quarter of the time by Arm's estimate. The kit has to confirm it ([SPEC §6.5](open_cros_lab/SPEC.md#65-the-network-on-a-neural-unit)) |
| Five microphones and feedback | **Done in the simulator** ([SPEC, M5g](open_cros_lab/SPEC.md#12-milestones)). The feedback path is a guess until the glasses are measured |

## Next

1. Open the right arm of the glasses, then measure and photograph it.
2. When the kit arrives: check the pins on its schematic, then go through
   [the steps](open_cros_lab/firmware/README.md#when-the-kit-arrives): one microphone, five, B6, B8.
3. Measure whether B8 is fast enough on the kit. The emulator says it will be close.
4. With the first wearable: measure the path from the speaker back to each microphone, and how
   the microphones hear each direction. Then train again on both.

## Decisions

| Date | Decision | Why |
| --- | --- | --- |
| Dec 24 | Radio, camera and USB data on the first board inside the frame ([draft plan](docs/glasses-board.md)) | The builder's choice |
| Dec 24 | Go straight to glasses. Pause the Teensy rig and the stock smart glasses | Wear and test as soon as possible |
| Dec 24 | Five microphones: two on each side, one above the nose | In simulation, ideal filters recover more words with five than with two |
| Dec 24 | Microphones inside the frame from the first version | The builder's choice |
| Dec 24 | Alif E4, developed on the DK-E8 kit | Low power, 8 microphone inputs, camera input, and memory for a much larger network |
| Dec 24 | First version keeps processor and battery in a pouch | No custom board needed, and no battery at the head |
| Dec 24 | Score words as well as HASPI | Evolution raised HASPI and never the words |
| Dec 23 | Neural networks and web research are allowed | Any kind of solution is welcome |

## Results worth knowing

**More microphones, December 24.** 198 `rank` scenes, ideal filters that know the clean speech, so
these are ceilings. Improvement over no device; `W` is the word measure and `J` the HASPI score:

| | `W` | `J` |
| --- | --- | --- |
| B6, two microphones, a real algorithm | +0.064 | +0.215 |
| Ideal fixed filter, 2 / 3 / 4 / 5 microphones | +0.059 / +0.105 / +0.131 / +0.151 | -0.078 / +0.024 / +0.076 / +0.114 |
| The same plus an ideal mask, 2 / 3 / 4 / 5 | +0.202 / +0.220 / +0.225 / +0.230 | +0.178 / +0.208 / +0.215 / +0.224 |

The third microphone here is the one above the nose. The code is on the branch
`mic-comparison`, which isn't merged.

**First long evolution run, December 23:** 140 iterations, $54, nothing better than B6. Details:
[SPEC §9.5](open_cros_lab/SPEC.md#95-budget-and-repeatability).

**Teensy rig, until December 23:** the live route worked on the bench. Loudness, delay and the
one-hour test were never measured. Log: [docs/archive/PROGRESS.md](docs/archive/PROGRESS.md).
