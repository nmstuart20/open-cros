# open-cros-sim

Offline simulator and scoring harness for one-ear hearing. [SPEC.md](SPEC.md)
has the design and milestones, and [GLASSES.md](../GLASSES.md) the device it is for.
**Status: M5g**, 2026-12-25: candidates can be checked, run through rendered scenes, scored,
tuned by ordinary search, trained, and evolved by a language model. The best so far is B8, a
trained network that hears five microphones. The program that runs it on the glasses' chip is
written, but has only run on an emulated one.

| Path | Contents |
| --- | --- |
| `crates/cros-abi/` | `no_std` contract: block size, sample rate, `Block`, `Out` |
| `crates/cros-dsp/` | `no_std` building blocks that candidates may use |
| `crates/cros-candidate/` | Shim that compiles one candidate file, for this computer and for a Cortex-M |
| `crates/crosim/` | The command-line tool: `gen`, `gate`, `run`, `unaided`, `oracle` and `report` |
| `crates/cros-kit/` | What the Alif kit does with sound: levels, algorithm, limiter and mute |
| `firmware/` | The rest of the program for the kit. Start with its [README](firmware/README.md) |
| `Containerfile` | The sandbox that candidates are compiled and run in |
| `evolve/` | Settings and instructions for evolution |
| `candidates/` | Baselines, later used as evolution seeds |
| `scenes/` | Development scene templates, one per stratum |
| `python/` | Renderer, scorer, tuner, network training, evolution and recording importer |
| `assets/` | Head-response file. Sources and licenses: [DATA_LICENSES.md](DATA_LICENSES.md) |
| `data/`, `cache/` | Recordings and rendered scenes, not in git |

```sh
cargo test                                       # everything
cargo run -p crosim -- gate candidates/b2_plain_cros.rs
```

`rust-toolchain.toml` pins the compiler; rustup installs it on first use.

## The gate

`crosim gate` exits 0 on pass, 1 if the candidate is rejected, and 2 if the check
could not run. It stops at the first of these to fail:

| Gate | Rejects |
| --- | --- |
| `lint` | Unsafe code, `static` items, `cfg`, other files, macros and attributes not on the allowlist |
| `build` | Anything that doesn't compile for both this computer and the Teensy's Cortex-M7, has over 64 KiB of state, or compiles for over 60 s |
| `tables` | More than 1,088 KiB of constants in the Cortex-M7 image |
| `run` | Panics, endless loops, stack overflow |
| `output` | NaN, or anything outside ±1.0 |
| `delay` | More than 32 samples of added delay, in steady noise or in noise that comes and goes like syllables, or output unrelated to any microphone |
| `feedback` | Whistling, if the path from the speaker back to the microphones was measured. On the assumed one it is only reported |
| `compute` | Anything too slow to count its instructions in 10 s (sandbox only) |

**Weights:** if `name.weights` lies next to `name.rs`, the candidate can read it as
`crate::WEIGHTS`, a constant slice of bytes. It counts as constant tables. Its layout is up
to the candidate.

**Whistling:** the gate lets the microphones hear the speaker, and prints how much louder the
path between them could be before the program whistles. The path is
`assets/feedback_placeholder.json`, an estimate, until ours is measured. `--feedback FILE`
takes another, and `--feedback-db 6` makes it 6 dB louder. SPEC §5.4 has the format.

The gate runs the candidate. Without `--sandbox`, only use it on code you would be
willing to run yourself.

### The sandbox

`gate --sandbox` and `run --sandbox` compile and run the candidate in a container with no
network, a read-only file system, no privileges, and limits on memory, processes and time.
Only the source and the two microphone signals go in, over a pipe. This needs
[Podman](https://podman.io/), and the image, which takes about two minutes to build:

```sh
podman machine start # only on macOS
podman build --network=host -t open-cros-lab-sandbox .
cargo test --test sandbox -- --ignored # deliberately bad candidates
```

Rebuild the image after changing `cros-abi`, `cros-dsp` or how candidates are built;
`crosim` refuses an image that doesn't match it. The sandbox also counts instructions, on
this computer's processor and not the Teensy's.

A candidate that broke out of safe Rust could still see the other scenes' microphone
signals inside its container, but not clean stems, scores or files.

Two gates are weaker than they look:

- **Stack** is only checked roughly. The candidate gets 32 KiB on this computer, or
  more where memory pages are large, not 16 KiB on the target. M7 needs a real check.
- **Delay** is measured with noise, steady and in bursts. A candidate that only adds delay
  to something else, such as a musical pitch, would pass. One that is silent on every probe
  passes `gate`, but `run` then measures it in the scenes (SPEC §6.3).

## Scenes

Needs [uv](https://docs.astral.sh/uv/), which installs Python 3.13 and the locked
packages. First get the recordings: download `dev-clean.tar.gz` (322 MiB) from
https://www.openslr.org/12/, check its MD5 against `DATA_LICENSES.md`, unpack it, then:

```sh
cd python
uv run import_librispeech.py path/to/LibriSpeech ../data/dev
mkdir -p ../data/easycom ../cache
curl -L --fail -o ../data/easycom/Device_ATFs_v2.h5 "https://media.githubusercontent.com/media/facebookresearch/EasyComDataset/main/Calibration/Array%20Transfer%20Functions/Device_ATFs_v2.h5"
uv run import_easycom.py ../data/easycom/Device_ATFs_v2.h5 ../data/glasses.sofa
cd ..
cargo run -p crosim -- gen scenes/*.toml --split screen --count 352 \
  --sources data/dev/sources.toml --head assets/mit_kemar_normal_pinna.sofa \
  --mics data/glasses.sofa --out cache/screen.jsonl
cd python
uv run render.py ../cache/screen.jsonl --sources ../data/dev/sources.toml
uv run pytest
```

The second file, 66 MB, is for **non-commercial use only** ([DATA_LICENSES.md](DATA_LICENSES.md)).

### The situations

`scenes/` has eleven templates, one per stratum. In seven the talker competes with babble. In
the four `cocktail_*` ones the competition is one to four single talkers, called rivals, and
in `cocktail_turns` two people talk to the listener in turn. SPEC §4.6 has the rules.

A template says who the target is, and the score follows that person. In every scene the
listener faces whoever is talking to them, and rivals are at least 60 degrees from the front.

### Ears and microphones

`--head` says what the ears hear and `--mics` what the microphones hear. Each is a SOFA file
with a response at each point for every direction, so another pair of glasses needs only
another file. It holds two microphones (left, right) or five (left, right, left rear, right
rear, center). Programs that use only two sound the same with either.

| Model | `--mics` | Where the microphones are |
| --- | --- | --- |
| Glasses | `data/glasses.sofa` | Where our five are planned: on the outside of each temple just behind the hinge, 31 mm behind those, and above the nose |
| At the ears | `assets/mit_kemar_normal_pinna.sofa` | In the ears. Needs no download, but isn't realistic |

The glasses responses were measured on a dummy head wearing a different frame (EasyCom). It
has only one microphone at each of these places, so the front pair comes from its left one and
the rear pair from its right one. At the front pair, compared with the ear, sound from the front arrives 0.17 ms earlier, and from behind 0.11 ms
later.

### Manifests

`sources.toml` lists 16 kHz mono WAV files; the format is at the top of
`crates/crosim/src/catalog.rs`. `gen` fails if two splits in it share a talker, a
recording or identical audio. It can't see a holdout catalog kept on another machine,
so check that one separately.

Each output line is one scene, and the scene hash is the SHA-256 of that line
without its newline. The line holds the hashes of the recordings and both response
files, plus the renderer version, so changing any of them changes the scene hash.

The listener faces +x, with +y to their left. A draw is thrown away if a source
falls outside the room or the room can't have the drawn reverberation time. `gen`
prints how many draws fit. A low share means the scenes lean toward larger rooms
and nearer sources than the template asks for.

### Rendered audio

`render.py` writes each scene to `cache/scenes/<scene hash>/` and skips scenes already
there: target and noise at the good ear and at each microphone, and `ref.wav`. All are float32 in pascals. Noise is stored at 0 dB SNR.

- **Repeatable on one machine, not across machines.** The same setup gives identical
  files. Another CPU or operating system may differ in the last digits, so compare
  scores only within one cache.
- **Both response files are equalized** so that their average over all directions is flat.
  The raw KEMAR data also contains the test loudspeaker and the ear canal.
- **Nothing below 80 Hz.** The image-source method builds up a false boom there.
- **Reverberation runs long.** In flat, reverberant rooms it lasts up to about 25%
  longer than `rt60_s` asks for, a limit of Sabine's formula.

## Running a candidate

```sh
cargo build --release -p crosim
target/release/crosim unaided --scenes cache/screen.jsonl --out cache/runs/unaided
target/release/crosim run candidates/b2_plain_cros.rs \
  --scenes cache/screen.jsonl --out cache/runs/b2
```

Each result is what the good ear hears: float32, in pascals, named by scene hash. `run`
gates the candidate first and writes nothing if any scene fails. Each scene gets a new
process, which receives only the five microphone signals.

The microphones don't hear the speaker here, so that scores stay comparable. With
`--closed-loop` they do. `run` also measures the margin to whistling in one scene of each template,
because programs amplify speech and the noise that the gate plays differently.

`crates/crosim/src/device.rs` models the rest of the device: microphone noise, speaker,
limiter and the fixed 3 ms delay. The limiter copies the one in `lib/cros_core`, with
the 85 dB SPL peak ceiling from [docs/safety.md](../docs/safety.md).

## Scoring

```sh
target/release/crosim oracle --scenes cache/screen.jsonl --out cache/runs/o2
cd python
uv run score.py ../cache/runs/unaided ../cache/runs/b2 ../cache/runs/o2
cd ..
target/release/crosim report cache/runs/b2 cache/runs/o2 --o1 cache/runs/b2 \
  --scenes cache/screen.jsonl --unaided cache/runs/unaided
```

`score.py` writes `scores.json` into each folder. Each score takes about 1 s of one
core, almost all of it HASPI. Ears that haven't changed are not scored again.

`report` prints `J`, the mean improvement, the share of harmed scenes, each stratum
and the worst scenes, for STOI and HASPI. `--o1` adds the ceiling for simply switching
that run on and off (O1). `oracle` makes the rough ceiling for filtering (O2).

- **HASPI is changed in one way.** It normally lines the two signals up itself, and in
  noise it often picked a point tens of milliseconds off. `score.py` gives it the known
  alignment instead. Scores are therefore not comparable with stock `pyclarity`.
- **Hearing:** normal by default. `--audiogram my.audiogram.json` takes a JSON list of
  hearing loss at 250, 500, 1000, 2000, 4000 and 6000 Hz. Git ignores that file name.
- STOI ignores overall level. Only HASPI notices sound that is too quiet.

### First results

HASPI improvement over no device on 352 `screen` scenes, 32 per stratum, with normal
hearing and the glasses microphones. B4 is tuned and B6 is trained. The full table comes from `crosim report`.

| | J | Mean | Harmed | Best stratum | Worst stratum |
| --- | --- | --- | --- | --- | --- |
| B1 mute | 0 | 0 | 0% | | |
| B2 plain CROS | -0.169 | -0.022 | 29% | `deaf_noise_good` +0.101 | `good_noise_deaf` -0.147 |
| B3 gate | -0.136 | -0.018 | 29% | `deaf_noise_good` +0.093 | `good_noise_deaf` -0.107 |
| B4 tuned gate | -0.003 | -0.000 | 0% | | |
| B5 band gate | -0.144 | -0.017 | 28% | `deaf_noise_good` +0.096 | `good_noise_deaf` -0.096 |
| **B6 network** | **+0.207** | **+0.217** | 1% | `deaf_noise_good` +0.398 | `cocktail_around` +0.061 |
| O1 ideal switch | +0.033 | +0.033 | 0% | `deaf_noise_good` +0.102 | `good_noise_deaf` +0.002 |
| O2 ideal mask, +12 dB | +0.147 | +0.200 | 6% | `deaf_noise_good` +0.409 | `front_quiet` -0.015 |

Plain CROS helps in `deaf_quiet` by +0.052 (95% interval +0.004 to +0.104). With rival
talkers, no baseline but B6 helps by more than 0.03 (SPEC §4.6).

**B7, a larger network with a better training goal, beats B6.** On `screen` its J is +0.240. On
`screen` and `rank` together, a speech recognizer used for nothing else (Parakeet) gets 49% of
the words right with it, 44% with B6 and 28% with no device.

**B8, with five microphones, beats B7.** On `screen` its J is +0.316, and Parakeet gets 58% of the
words right with it. It was also trained not to whistle: on the assumed path from the speaker back
to the microphones it has 7 to 9 dB to spare and still gets 55% right, while B6 and B7 whistle
there. SPEC §8 has every situation.

![Change in HASPI in each situation for plain CROS, the tuned gate and ideal filtering](reports/headroom.svg)

### Is HASPI right?

Partly. A speech recognizer (Whisper) that B6 was not trained on agrees that B6 helps, but it
sees far more room above B6 than HASPI does. The last part of B6's training doubled its HASPI
gain without adding any words (SPEC §7.5):

| | HASPI, mean | Words right on `screen` | Change, 95% interval |
| --- | --- | --- | --- |
| No device | 0 | 23.6% | |
| B2 plain CROS | -0.022 | 21.9% | -3.8 to +0.3 points |
| B6 network | +0.217 | 33.0% | +6.8 to +12.1 points |
| O2 ideal mask | +0.200 | 50.6% | +23.5 to +30.7 points |

```sh
cd python
uv run --script recognize.py ../cache/screen.jsonl ../cache/runs/screen \
    unaided b2_plain_cros b6_network o2_ideal_mask
```

This downloads the recognizer (460 MB) once and then runs on this computer. It takes about
0.4 s per file on a laptop's GPU. The first run named is the one others are compared with.
`--recognizer parakeet` uses a second one (2.3 GB), which no score here uses.

## Tuning and headroom

`tune.py` searches the constants of B3 for the best `J`. It uses the `rank` split, whose
talkers are not in `screen`, and writes the winner as an ordinary candidate:

```sh
cd python
uv run tune.py ../candidates/b3_gate.rs ../candidates/b4_tuned_gate.rs \
    --scenes ../cache/rank.jsonl --per-template 8
```

With `--per-template 8` this takes about an hour on 8 cores. The winner is almost mute, because under the
current penalty no setting of this gate beats silence (SPEC §8).

`headroom.py` compares a baseline with the ideal mask and draws the chart above.

### How much depends on the simulation's assumptions

Measured with the microphones at the ears, before the glasses responses existed. Plain
CROS on the same 224 scenes with one thing changed. "Close" puts the talker at 0.5
to 0.8 m instead of 0.8 to 2.0 m. "Dry" uses 0.15 to 0.25 s of reverb instead of 0.25 to
0.8 s.

| Stratum | As specified | Close | Dry | Close and dry |
| --- | --- | --- | --- | --- |
| `good_noise_deaf` | -0.189 | -0.222 | -0.236 | -0.238 |
| `deaf_noise_good` | +0.118 | +0.169 | +0.216 | +0.248 |
| `front_noise_deaf` | -0.054 | -0.075 | -0.178 | -0.177 |
| `front_noise_good` | -0.015 | +0.049 | +0.061 | +0.080 |
| `front_diffuse` | -0.033 | -0.011 | -0.026 | -0.021 |
| `deaf_quiet` | +0.055 | +0.052 | +0.003 | +0.004 |
| `front_quiet` | -0.047 | -0.036 | -0.025 | -0.024 |
| Mean | -0.024 | -0.011 | -0.026 | -0.018 |

The head responses were measured at 1.4 m, so close talkers get up to about 2.5 dB too
little head shadow.

With the talker on the deaf side, the benefit is steady for device delays from 1 to 10 ms
and mostly gone at 0 ms (`--device-delay`), where the open ear and the copy partly cancel.

## Training a network

B6 is a small recurrent network that sets the gain of 48 frequency bands for both
microphones, 250 times a second. Its weights come from data for non-commercial use, so they
aren't in git, and training takes a few hours on a laptop's GPU. Download
`train-clean-100.tar.gz` (6 GB) from https://www.openslr.org/12/, unpack it, then:

```sh
cd python
uv run import_librispeech.py path/to/LibriSpeech ../data/train --subset train-clean-100
cd ..
target/release/crosim gen scenes/*.toml --split train --count 2200 \
  --sources data/train/sources.toml --head assets/mit_kemar_normal_pinna.sofa \
  --mics data/glasses.sofa --out cache/train.jsonl
cd python
uv run responses.py ../cache/train.jsonl ../data/train/responses
uv run train.py ../data/train ../cache/train/first --haspi-weight 0 --batch 32
uv run train.py ../data/train ../cache/train/second --start ../cache/train/first/network.pt \
    --steps 4000 --rate 1e-3 --seed 2
cp ../cache/train/second/network.weights ../candidates/b6_network.weights
```

B7 has 384 units instead of 112, and its second run learns from a speech model (WavLM, a 380 MB
download) instead of STOI's measure. That took 1 hour 40 minutes in all on an RTX 3060, and
7 GB of its memory:

```sh
uv run train.py ../data/train ../cache/train/b7_first --hidden 384 --haspi-weight 0 --batch 32
uv run --with transformers==5.27.1 train.py ../data/train ../cache/train/b7_second \
    --start ../cache/train/b7_first/network.pt --hidden 384 --match-weight 0 --speech-weight 5 \
    --steps 4000 --rate 1e-3 --seed 2
cp ../cache/train/b7_second/network.weights ../candidates/b7_network.weights
```

B8 hears all five microphones, and in training they also hear the speaker. It took 2 hours
40 minutes on the same GPU:

```sh
uv run train.py ../data/train ../cache/train/b8_first --five \
    --feedback ../assets/feedback_placeholder.json --haspi-weight 0 --batch 32
uv run --with transformers==5.27.1 train.py ../data/train ../cache/train/b8_second --five \
    --feedback ../assets/feedback_placeholder.json --start ../cache/train/b8_first/network.pt \
    --match-weight 0 --speech-weight 5 --steps 4000 --rate 1e-3 --seed 2
cp ../cache/train/b8_second/network.weights ../candidates/b8_network.weights
```

| File | What it does |
| --- | --- |
| `responses.py` | Computes how 2,200 rooms sound, so that training can put new speech in them |
| `network.py` | The networks and their filters, exactly as `candidates/b6_network.rs`, `b7_network.rs` and `b8_network.rs` run them |
| `soft_haspi.py` | An approximation of HASPI that has a gradient |
| `speech_features.py` | How alike two sounds are to WavLM |
| `train.py` | Mixes new scenes for every step, and learns |
| `npu.py` | Converts B8's network for the neural units of the glasses' chip |

A GPU is used if there is one, but none is needed. A run on a GPU may not repeat exactly.
The score of a saved weights file does.

### For the neural units

`npu.py` turns B8's network into a file for the chip's neural units, compiles it with Arm's
Vela, estimates the time, and checks that the sound stays the same (SPEC §6.5). The ranges of
its signals come from a few training scenes, which have to be rendered first:

```sh
mkdir -p ../cache/npu
awk 'NR % 70 == 1' ../cache/train.jsonl > ../cache/npu/ranges.jsonl
uv run render.py ../cache/npu/ranges.jsonl --sources ../data/train/sources.toml
uv run npu.py ../candidates/b8_network.weights ../cache/npu \
    --ranges ../cache/npu/ranges.jsonl --scenes ../cache/select.jsonl
```

It also writes `u55/kit/`, which [the kit's program](firmware/README.md) needs. The files contain
the weights, so they stay out of git too.

## Evolution

`evolve.py` runs [OpenEvolve](https://github.com/algorithmicsuperintelligence/openevolve):
a language model rewrites candidates, and the score decides which ones it builds on. It
needs the sandbox image, the `claude` command signed in, B6's weights, and the scenes of all
three stages, `rank` included:

```sh
target/release/crosim gen scenes/*.toml --split select --count 77 \
  --sources data/dev/sources.toml --head assets/mit_kemar_normal_pinna.sofa \
  --mics data/glasses.sofa --out cache/select.jsonl # and render it, as above
cd python
uv run evolve.py ../cache/evolve/trial --iterations 20 --budget-usd 10
uv run evolve.py ../cache/evolve/trial --summary
uv run evolve.py ../cache/evolve/trial --resume --iterations 40 --budget-usd 20
uv run words.py ../cache/evolve/trial --finalists 5 # evolve.py ends with this
```

The run folder keeps every prompt, response, program, score and call. `--budget-usd` counts
list prices, which a Claude subscription is not billed by. The model can search and read the
web, and on two of the four islands it must, but it can't read files or run code here. Its prompt holds `evolve/system_message.md`,
the two crates it can use, earlier programs and their scores.

`evaluator.py` scores a program in three stages of 99, 77 and 396 scenes (SPEC §7.3) and
stops at the first one it fails. The last stage counts two things about equally: HASPI, and how
probable Whisper finds the words that were really said (`confidence.py`, SPEC §7.5).

**Stopping and resuming.** A run ends early at its budget, after three failed calls in a row
(a usage limit, for example), if the evaluator breaks, or if you create a file called `stop`
in its folder. Programs already paid for are scored first, and `--summary` says why it
stopped. `--resume` goes on from there. Give it the iterations and the budget of the whole
run, not what is left. It uses the settings, `crosim` and weights copied into the folder at
the start, so later changes here don't affect it. After a crash it goes back to the last
checkpoint, at most a few iterations.

**Better than B6 takes more than a higher score.** `words.py` plays the best programs in all
748 scenes of `screen` and `rank`, and none counts as better than B6 unless the second
recognizer, Parakeet, gets at least as many words right with it. The run's `verdict.json` has the result, and
`best/` in the same folder goes by score alone (SPEC §7.5).

### First long run, 2026-12-23

140 of 200 iterations, half with Claude Opus 5.6 and half with Sonnet 5.6, for $54 at list
prices. The calls then failed, most likely at a usage limit. **Nothing counts as better than B6:**
the best programs had a slightly higher `J` and fewer words right. Since then the last stage
counts words too, and runs from before that can't be resumed (SPEC §7.5, §9.5).

### Pilot, 2026-12-23

This was before the model had web tools, and with the microphones at the ears and no rival
talkers, so these scores can't be compared with new ones. 20 iterations with Claude Sonnet 5.6 took 15
minutes and cost $1.47 at list prices, $0.07 each. All 19 programs that could be read compiled and passed every gate. One answer was
malformed. 3 reached stage 2 and 1 reached stage 3.

**No program beat silence.** The best has `J` of -0.003, and is almost silent itself. The
useful ones are filter banks that compare the two sides band by band:

| | J | Mean | Harmed |
| --- | --- | --- | --- |
| B3, where island 0 started (63 scenes) | -0.125 | -0.007 | 24% |
| Iteration 17 (63 scenes) | -0.013 | +0.008 | 3% |
| Iteration 17 (252 scenes) | -0.041 | +0.001 | 8% |
| Iteration 20 (63 scenes) | -0.037 | +0.014 | 11% |
| Iteration 20 (252 scenes) | -0.062 | +0.004 | 13% |

The larger set is harder on both, so stage 1 is not throwing away winners.

Scored again on today's scenes, iterations 11 and 17 are the best of the pilot's programs that
play. They are in `candidates/` as `pilot_11.rs` and `pilot_17.rs`, and the next run starts two
islands from them and two from B6 (SPEC §9.2).
