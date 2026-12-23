//! Copies the candidate named by `CROS_CANDIDATE` to where `lib.rs` includes it.

use std::{env, fs, path::PathBuf};

fn main() {
    println!("cargo::rerun-if-env-changed=CROS_CANDIDATE");

    let source = env::var_os("CROS_CANDIDATE")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap())
                .join("../../candidates/b2_plain_cros.rs")
        });
    println!("cargo::rerun-if-changed={}", source.display());

    let dest = PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("candidate.rs");
    if let Err(e) = fs::copy(&source, dest) {
        panic!("cannot read candidate {}: {e}", source.display());
    }
}
