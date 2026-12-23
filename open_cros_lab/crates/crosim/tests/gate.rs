//! Runs real candidates through the `crosim gate` command and the compiler.

use std::{
    fs,
    path::Path,
    process::{Command, Output},
    time::{Duration, Instant},
};

use crosim::build::{BuildError, build};

const PLAIN_CROS: &str = include_str!("../../../candidates/b2_plain_cros.rs");
const LIMIT: Duration = Duration::from_secs(120);

fn gate_path(path: &Path) -> Output {
    Command::new(env!("CARGO_BIN_EXE_crosim"))
        .arg("gate")
        .arg(path)
        .output()
        .unwrap()
}

fn gate(source: &str) -> Output {
    let file = tempfile::NamedTempFile::new().unwrap();
    fs::write(file.path(), source).unwrap();
    gate_path(file.path())
}

#[track_caller]
fn assert_rejected(output: &Output, expected: &str) {
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert_eq!(output.status.code(), Some(1), "{stderr}");
    assert!(stderr.contains(expected), "{stderr}");
}

/// Plain CROS with `extra` items added.
fn with(extra: &str) -> String {
    format!("{PLAIN_CROS}\n{extra}\n")
}

#[test]
fn every_checked_in_candidate_passes() {
    let dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../candidates");
    let mut count = 0;
    for entry in fs::read_dir(dir).unwrap() {
        let path = entry.unwrap().path();
        let output = gate_path(&path);
        assert!(output.status.success(), "{}: {output:?}", path.display());
        count += 1;
    }
    assert!(count > 0);
}

#[test]
fn unsafe_is_rejected_by_the_lint_and_by_the_compiler() {
    let source = with("pub fn f(p: *const f32) -> f32 { unsafe { *p } }");
    assert_rejected(&gate(&source), "rejected (lint): line 21: `unsafe`");

    // The second layer must hold even if the lint misses something.
    let Err(BuildError::Rejected(log)) = build(&source, LIMIT) else {
        panic!("the compiler accepted unsafe code");
    };
    assert!(
        log.contains("unsafe_code") || log.contains("unsafe-code"),
        "{log}"
    );
}

#[test]
fn include_str_is_rejected_before_compiling() {
    let file = concat!(env!("CARGO_MANIFEST_DIR"), "/Cargo.toml");
    let source = with(&format!("pub const S: &str = include_str!({file:?});"));
    assert_rejected(&gate(&source), "(lint): line 21: macro `include_str!`");

    // Shows why the lint is needed: the compiler alone lets this through.
    build(&source, LIMIT).expect("compiles without the lint");
}

#[test]
fn renamed_include_str_is_a_real_exploit_and_is_rejected() {
    let file = concat!(env!("CARGO_MANIFEST_DIR"), "/Cargo.toml");
    let source = with(&format!(
        "use core::include_str as matches; pub const S: &str = matches!({file:?});"
    ));
    assert_rejected(&gate(&source), "cannot rename anything to `matches`");
    build(&source, LIMIT).expect("compiles without the lint");
}

#[test]
fn std_and_heap_are_unavailable() {
    assert_rejected(&gate(&with("pub type T = std::vec::Vec<u8>;")), "(build)");
    assert_rejected(&gate(&with("pub type T = alloc::vec::Vec<u8>;")), "(build)");
}

#[test]
fn libm_is_available() {
    let output = gate(&with("pub fn f(x: f32) -> f32 { libm::sinf(x) }"));
    assert!(output.status.success(), "{output:?}");
}

#[test]
fn contract_violations_are_rejected() {
    let wrong_signature = PLAIN_CROS.replace("x: &Block", "x: &mut Block");
    assert_rejected(&gate(&wrong_signature), "mismatched types");

    let sized = |bytes: usize| {
        PLAIN_CROS
            .replace("gain: f32,", &format!("gain: f32, pad: [u8; {bytes}],"))
            .replace("gain: 1.0", &format!("gain: 1.0, pad: [0; {bytes}]"))
    };
    let largest_pad = 64 * 1024 - size_of::<f32>();
    assert!(gate(&sized(largest_pad)).status.success());
    assert_rejected(&gate(&sized(largest_pad + 1)), "larger than 64 KiB");
}

#[test]
fn endless_const_code_times_out() {
    let source = with(
        "#[allow(long_running_const_eval)] pub const N: u32 = { let mut n = 0u32; loop { n ^= 1; } };",
    );
    let limit = Duration::from_secs(5);
    let start = Instant::now();
    let result = build(&source, limit);
    assert!(matches!(result, Err(BuildError::TimedOut(_))), "{result:?}");
    assert!(start.elapsed() < limit + Duration::from_secs(5));
}

#[test]
fn a_missing_file_is_a_tool_error_not_a_rejection() {
    let output = gate_path(Path::new("no/such/candidate.rs"));
    assert_eq!(output.status.code(), Some(2));
}
