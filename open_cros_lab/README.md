# open-cros-sim

Offline simulator and scoring harness for one-ear hearing. [SPEC.md](SPEC.md)
has the design and milestones. **Status: M0**, the candidate contract and gate.
Nothing renders, runs or scores audio yet.

| Path | Contents |
| --- | --- |
| `crates/cros-abi/` | `no_std` contract: block size, sample rate, `Block`, `Out` |
| `crates/cros-candidate/` | Shim that compiles one candidate file and checks it fits the contract |
| `crates/crosim/` | The command-line tool. Only `gate` exists so far. |
| `candidates/` | Baselines, later used as evolution seeds |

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
