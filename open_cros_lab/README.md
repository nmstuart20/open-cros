# open-cros-sim

Offline simulator and scoring harness for one-ear hearing. [SPEC.md](SPEC.md)
has the design and milestones. **Status: M4**: candidates can be checked, run
through rendered scenes, scored and tuned by ordinary search.

| Path | Contents |
| --- | --- |
| `crates/cros-abi/` | `no_std` contract: block size, sample rate, `Block`, `Out` |
| `crates/cros-dsp/` | `no_std` building blocks that candidates may use |
| `crates/cros-candidate/` | Shim that compiles one candidate file, for this computer and for a Cortex-M |
| `crates/crosim/` | The command-line tool: `gen`, `gate`, `run`, `unaided`, `oracle` and `report` |
| `candidates/` | Baselines, later used as evolution seeds |
| `scenes/` | Development scene templates, one per stratum |
| `python/` | Renderer, scorer and recording importer |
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
| `tables` | More than 128 KiB of constants in the Cortex-M7 image |
| `run` | Panics, endless loops, stack overflow |
| `output` | NaN, or anything outside ±1.0 |
| `delay` | More than 32 samples of added delay, or output unrelated to either microphone |

It is not a sandbox, and it runs the candidate. Until the container from SPEC §10.1
exists (M5), only use it on code you would be willing to run yourself.

Two gates are weaker than they look:

- **Stack** is only checked roughly. The candidate gets 32 KiB on this computer, or
  more where memory pages are large, not 16 KiB on the target. M7 needs a real check.
- **Delay** is measured with steady noise at three level combinations. A candidate that
  only adds delay in some other situation, such as during speech, would pass.

## Scenes

Needs [uv](https://docs.astral.sh/uv/), which installs Python 3.13 and the locked
packages. First get the recordings: download `dev-clean.tar.gz` (322 MiB) from
https://www.openslr.org/12/, check its MD5 against `DATA_LICENSES.md`, unpack it, then:

```sh
cd python
uv run import_librispeech.py path/to/LibriSpeech ../data/dev
cd ..
mkdir -p cache
cargo run -p crosim -- gen scenes/*.toml --split screen --count 64 \
  --sources data/dev/sources.toml --head assets/mit_kemar_normal_pinna.sofa \
  --out cache/screen.jsonl
cd python
uv run render.py ../cache/screen.jsonl --sources ../data/dev/sources.toml
uv run pytest
```

### Manifests

`sources.toml` lists 16 kHz mono WAV files; the format is at the top of
`crates/crosim/src/catalog.rs`. `gen` fails if two splits in it share a talker, a
recording or identical audio. It can't see a holdout catalog kept on another machine,
so check that one separately.

Each output line is one scene, and the scene hash is the SHA-256 of that line
without its newline. The line holds the hashes of the recordings and the head
file, plus the renderer version, so changing any of them changes the scene hash.

The listener faces +x, with +y to their left. A draw is thrown away if a source
falls outside the room or the room can't have the drawn reverberation time. `gen`
prints how many draws fit. A low share means the scenes lean toward larger rooms
and nearer sources than the template asks for.

### Rendered audio

`render.py` writes each scene to `cache/scenes/<scene hash>/` and skips scenes already
there. All stems are float32 in pascals. Noise is stored at 0 dB SNR.

- **Repeatable on one machine, not across machines.** The same setup gives identical
  files. Another CPU or operating system may differ in the last digits, so compare
  scores only within one cache.
- **Head responses are equalized** so that their average over all directions is flat.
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
process, which receives only the two microphone signals.

`crates/crosim/src/device.rs` models the rest of the device: microphone noise, speaker,
limiter and the fixed 3 ms delay. The limiter copies the one in `lib/cros_core`, with
the 85 dB SPL peak ceiling from PLAN.md.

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

HASPI improvement over no device on 224 `screen` scenes, 32 per stratum, with normal
hearing. Only B4 is tuned. The full table comes from `crosim report`.

| | J | Mean | Harmed | Best stratum | Worst stratum |
| --- | --- | --- | --- | --- | --- |
| B1 mute | 0 | 0 | 0% | | |
| B2 plain CROS | -0.200 | -0.024 | 30% | `deaf_noise_good` +0.118 | `good_noise_deaf` -0.189 |
| B3 gate | -0.145 | -0.014 | 27% | `deaf_noise_good` +0.114 | `good_noise_deaf` -0.127 |
| B4 tuned gate | -0.006 | -0.000 | 0% | | |
| B5 band gate | -0.134 | -0.013 | 28% | `deaf_noise_good` +0.111 | `good_noise_deaf` -0.114 |
| O1 ideal switch | +0.040 | +0.040 | 0% | `deaf_noise_good` +0.121 | `good_noise_deaf` 0 |
| O2 ideal mask, +12 dB | +0.093 | +0.176 | 9% | `deaf_noise_good` +0.443 | `front_quiet` -0.029 |

Plain CROS helps in `deaf_quiet` by +0.055 (95% interval +0.020 to +0.091).

![Change in HASPI in each situation for plain CROS, the tuned gate and ideal filtering](reports/headroom.svg)

## Tuning and headroom

`tune.py` searches the constants of B3 for the best `J`. It uses the `rank` split, whose
talkers are not in `screen`, and writes the winner as an ordinary candidate:

```sh
cd python
uv run tune.py ../candidates/b3_gate.rs ../candidates/b4_tuned_gate.rs \
    --scenes ../cache/rank.jsonl
```

This takes about 35 minutes on 8 cores. The winner is almost mute, because under the
current penalty no setting of this gate beats silence (SPEC §8).

`headroom.py` compares a baseline with the ideal mask and draws the chart above.

### How much depends on the simulation's assumptions

Plain CROS on the same 224 scenes with one thing changed. "Close" puts the talker at 0.5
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
