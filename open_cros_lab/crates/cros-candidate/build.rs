//! Copies the candidate named by `CROS_CANDIDATE`, and its weights named by
//! `CROS_WEIGHTS`, to where `lib.rs` includes them.

use std::{
    env, fs,
    path::{Path, PathBuf},
};

fn main() {
    println!("cargo::rerun-if-env-changed=CROS_CANDIDATE");
    println!("cargo::rerun-if-env-changed=CROS_WEIGHTS");

    let source = env::var_os("CROS_CANDIDATE")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap())
                .join("../../candidates/b2_plain_cros.rs")
        });
    fs::write(output("candidate.rs"), read(&source)).unwrap();

    let weights = match env::var_os("CROS_WEIGHTS") {
        Some(path) => read(Path::new(&path)),
        None => Vec::new(),
    };
    fs::write(output("candidate.weights"), weights).unwrap();
}

fn output(name: &str) -> PathBuf {
    PathBuf::from(env::var_os("OUT_DIR").unwrap()).join(name)
}

fn read(path: &Path) -> Vec<u8> {
    println!("cargo::rerun-if-changed={}", path.display());
    match fs::read(path) {
        Ok(contents) => contents,
        Err(e) => panic!("cannot read {}: {e}", path.display()),
    }
}
