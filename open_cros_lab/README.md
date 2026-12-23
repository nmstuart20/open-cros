# open-cros-sim

Offline simulator and scoring harness for one-ear hearing. [SPEC.md](SPEC.md)
has the design and milestones. **Status: M1a**: the candidate gate and scene
generator work. Nothing renders, runs or scores audio yet.

| Path | Contents |
| --- | --- |
| `crates/cros-abi/` | `no_std` contract: block size, sample rate, `Block`, `Out` |
| `crates/cros-candidate/` | Shim that compiles one candidate file and checks it fits the contract |
| `crates/crosim/` | The command-line tool. `gate` and `gen` exist so far. |
| `candidates/` | Baselines, later used as evolution seeds |
| `scenes/` | Development scene templates, one per stratum |

```sh
cargo test                                       # everything
cargo run -p crosim -- gate candidates/b2_plain_cros.rs
cargo build -p cros-candidate --target thumbv7em-none-eabihf   # Teensy 4.1
```

`rust-toolchain.toml` pins the compiler; rustup installs it on first use.

## The gate

`crosim gate` lints the source, then compiles it. It exits 0 on pass, 1 if the
candidate is rejected, and 2 if the check could not run.

It never runs the candidate, but it is not a sandbox. Until the container from
SPEC §10.1 exists (M5), only gate code you would be willing to compile yourself.
The delay, stack, constant-table and output checks from SPEC §6.2 are not here yet.

## Scenes

```sh
cargo run -p crosim -- gen scenes/*.toml --split screen --count 64 \
  --sources path/to/sources.toml --head path/to/kemar.sofa --out screen.jsonl
```

No recordings or head file are in the repository yet. `sources.toml` lists 16 kHz
mono WAV files; the format is at the top of `crates/crosim/src/catalog.rs`. `gen`
fails if two splits in it share a talker, a recording or identical audio. It can't
see a holdout catalog kept on another machine, so check that one separately.

Each output line is one scene, and the scene hash is the SHA-256 of that line
without its newline. The line holds the hashes of the recordings and the head
file, plus the renderer version, so changing any of them changes the scene hash.

The listener faces +x, with +y to their left. A draw is thrown away if a source
falls outside the room or the room can't have the drawn reverberation time. `gen`
prints how many draws fit. A low share means the scenes lean toward larger rooms
and nearer sources than the template asks for.
