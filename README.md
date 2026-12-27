# Open CROS

Open-source glasses for people who hear with one ear. CROS stands for *contralateral routing
of signal*: microphones on both sides of the frame pick up a talker on the deaf side, an
algorithm cleans up the sound, and a small speaker plays it at the hearing ear. That ear stays
open to the room.

The work has two tracks:

| Track | What it is | Read |
| --- | --- | --- |
| **Glasses** | A cheap pair of Bluetooth glasses, rebuilt with five microphones and our own processor | [GLASSES.md](GLASSES.md) |
| **Algorithms** | A simulator that scores, trains and evolves the algorithms that will run on the glasses | [open_cros_lab/](open_cros_lab/README.md) |

- **Where things stand and what comes next:** [PROGRESS.md](PROGRESS.md)
- **Before anything goes on an ear:** [docs/safety.md](docs/safety.md)

This is a personal research project, not a medical device.

## What is where

| Path | Contents |
| --- | --- |
| `GLASSES.md` | Plan for the glasses: design, parts, steps, open questions |
| `PROGRESS.md` | Status of both tracks, decisions and next steps |
| `docs/safety.md` | Loudness limits, checks before wearing, and the self-fit |
| `docs/glasses-board.md` | Draft schematic plan for the board inside the glasses |
| `open_cros_lab/` | The simulator: [how to use it](open_cros_lab/README.md), [its specification](open_cros_lab/SPEC.md), [data licenses](open_cros_lab/DATA_LICENSES.md) |
| `docs/archive/` | [Older plans](docs/archive/README.md): the Teensy prototype and stock smart glasses |

**The Teensy bench rig is paused.** Its firmware is in `src/`, `lib/`, `test/`, `scripts/` and
`platformio.ini`, its diagrams in `docs/wiring/` and its logs in `docs/bench/`.
[docs/teensy-bench.md](docs/teensy-bench.md) says how to build and use it.
