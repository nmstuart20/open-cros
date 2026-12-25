//! Runs real candidates through the `crosim gate` command and the compiler.

use std::{
    fs,
    path::Path,
    process::{Command, Output},
    time::Duration,
};

use crosim::{
    Failure,
    build::build,
    feedback::Feedback,
    gate::{self, Passed, Place},
    host::play,
};

const PLAIN_CROS: &str = include_str!("../../../candidates/b2_plain_cros.rs");
const LIMIT: Duration = Duration::from_secs(120);

fn check(source: &str) -> Result<Passed, Failure> {
    check_on(source, &Feedback::load(None, 0.0).unwrap())
}

fn check_on(source: &str, feedback: &Feedback) -> Result<Passed, Failure> {
    gate::check(&source.into(), Place::Here, feedback)
}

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
        if path.extension().is_none_or(|extension| extension != "rs") {
            continue;
        }
        // Their weights are not in the repository. test_network.py checks them with others.
        let learned = ["b6_network.rs", "b7_network.rs", "b8_network.rs"];
        let learned = learned.iter().any(|name| path.ends_with(name));
        if learned && !path.with_extension("weights").exists() {
            continue;
        }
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
    let Err(Failure::Rejected { detail: log, .. }) = build(&source.as_str().into(), LIMIT) else {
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
    build(&source.as_str().into(), LIMIT).expect("compiles without the lint");
}

#[test]
fn renamed_include_str_is_a_real_exploit_and_is_rejected() {
    let file = concat!(env!("CARGO_MANIFEST_DIR"), "/Cargo.toml");
    let source = with(&format!(
        "use core::include_str as matches; pub const S: &str = matches!({file:?});"
    ));
    assert_rejected(&gate(&source), "cannot rename anything to `matches`");
    build(&source.as_str().into(), LIMIT).expect("compiles without the lint");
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
    let Err(Failure::Rejected { gate, detail }) =
        build(&source.as_str().into(), Duration::from_secs(5))
    else {
        panic!("endless code compiled");
    };
    assert_eq!(gate, "build");
    assert!(detail.contains("did not finish"), "{detail}");
}

#[test]
fn a_missing_file_is_a_tool_error_not_a_rejection() {
    let output = gate_path(Path::new("no/such/candidate.rs"));
    assert_eq!(output.status.code(), Some(2));
}

/// Plain CROS with its `process` body replaced.
fn processing(body: &str) -> String {
    let start = PLAIN_CROS.find("        for n in").unwrap();
    let end = PLAIN_CROS.find("    }\n}\n// EVOLVE-BLOCK-END").unwrap();
    format!("{}{body}\n{}", &PLAIN_CROS[..start], &PLAIN_CROS[end..])
}

/// Copies one side to the output, `samples` later.
fn delaying(side: &str, samples: usize) -> String {
    format!(
        "use cros_abi::{{Block, Out, BLOCK}};
        pub struct Algo {{ line: [f32; {samples}], at: usize }}
        impl Algo {{
            pub const fn new() -> Self {{ Self {{ line: [0.0; {samples}], at: 0 }} }}
            pub fn process(&mut self, x: &Block, y: &mut Out) {{
                for n in 0..BLOCK {{
                    y[n] = self.line[self.at];
                    self.line[self.at] = x.{side}[n];
                    self.at = (self.at + 1) % {samples};
                }}
            }}
        }}"
    )
}

#[track_caller]
fn assert_fails(source: &str, expected_gate: &str, expected: &str) {
    match check(source) {
        Err(Failure::Rejected { gate, detail }) => {
            assert_eq!(gate, expected_gate, "{detail}");
            assert!(detail.contains(expected), "{detail}");
        }
        Err(e) => panic!("expected a rejection, got {e:?}"),
        Ok(passed) => panic!("expected a rejection, got {:?}", passed.facts),
    }
}

#[test]
fn delay_is_measured_exactly_on_every_microphone() {
    assert_eq!(check(PLAIN_CROS).unwrap().facts.delay, Some(0));
    for side in ["deaf", "good", "deaf_rear", "good_rear", "center"] {
        assert_eq!(check(&delaying(side, 32)).unwrap().facts.delay, Some(32));
        assert_fails(&delaying(side, 33), "delay", "adds 33 samples");
    }
}

#[test]
fn delay_cannot_be_hidden() {
    // Longer than the search range.
    assert_fails(&delaying("deaf", 4000), "delay", "does not follow");
    // Of one microphone out of five, while the others are on time.
    let one_of_five = delaying("center", 40).replace(
        "y[n] = self.line[self.at];",
        "y[n] = 0.2 * (self.line[self.at] + x.good[n] + x.deaf[n] + x.good_rear[n] + x.deaf_rear[n]);",
    );
    assert_fails(&one_of_five, "delay", "adds 40 samples");
    // Only when the good side is quiet.
    let sometimes = delaying("deaf", 40).replace(
        "y[n] = self.line[self.at];",
        "y[n] = if x.good.iter().all(|g| g.abs() < 1.5e-3) { self.line[self.at] } else { x.deaf[n] };",
    );
    assert_fails(&sometimes, "delay", "adds 40 samples");
    // Only while the deaf side is much louder than it was lately, as in speech.
    let in_speech = delaying("deaf", 40)
        .replace("at: usize }", "at: usize, floor: f32 }")
        .replace("at: 0 }", "at: 0, floor: 1.0 }")
        .replace(
            "for n in 0..BLOCK {",
            "let level = x.deaf.iter().map(|d| d * d).sum::<f32>();
             self.floor = level.min(self.floor * 1.01);
             let speech = level > 10.0 * self.floor;
             for n in 0..BLOCK {",
        )
        .replace(
            "y[n] = self.line[self.at];",
            "y[n] = if speech { self.line[self.at] } else { x.deaf[n] };",
        );
    assert_fails(&in_speech, "delay", "adds 40 samples");
}

#[test]
fn compiler_errors_do_not_show_folders() {
    let output = gate(&with("pub fn f() -> f32 { 1 }"));
    assert_rejected(&output, "--> candidate.rs:21:");
    let home = env!("CARGO_MANIFEST_DIR");
    assert!(!String::from_utf8_lossy(&output.stderr).contains(home));
}

#[test]
fn mute_passes_with_no_delay_to_measure() {
    let mute = include_str!("../../../candidates/b1_mute.rs");
    assert_eq!(check(mute).unwrap().facts.delay, None);
}

#[test]
fn bad_output_is_rejected() {
    assert_fails(&processing("y.fill(f32::NAN);"), "output", "NaN");
    assert_fails(&processing("y.fill(f32::INFINITY);"), "output", "inf");
    assert_fails(&processing("y.fill(-1.001);"), "output", "outside");
}

#[test]
fn panics_and_stack_overflow_are_rejected() {
    assert_fails(&processing("panic!(\"on purpose\")"), "run", "on purpose");

    let stack = |bytes: usize| {
        processing(&format!(
            "let big = core::hint::black_box([1u8; {bytes}]);
             y[0] = 1e-6 * big[self.gain as usize] as f32 + x.deaf[0];
             y[1..].copy_from_slice(&x.deaf[1..]);"
        ))
    };
    assert!(check(&stack(12 * 1024)).is_ok());
    assert_fails(&stack(200 * 1024), "run", "crashed");
}

#[test]
fn an_endless_loop_times_out() {
    let source = processing("loop { core::hint::spin_loop(); }");
    let built = build(&source.as_str().into(), LIMIT).unwrap();
    let silence = std::array::from_fn(|_| vec![0.0; 16]);
    let feedback = Feedback::load(None, 0.0).unwrap();
    for feedback in [None, Some(&feedback)] {
        let result = play(&built.host, &silence, feedback, Duration::from_secs(1));
        let Err(Failure::Rejected { gate, detail }) = result else {
            panic!("an endless loop finished");
        };
        assert_eq!(gate, "run");
        assert!(detail.contains("did not finish"), "{detail}");
    }
}

#[test]
fn large_constant_tables_are_rejected() {
    // Every entry differs and is reachable, so nothing can be optimized away.
    let table = |entries: usize| {
        format!(
            "{}\nconst TABLE: [u32; {entries}] = {{
                let mut t = [0; {entries}];
                let mut i = 0;
                while i < {entries} {{ t[i] = (i as u32).wrapping_mul(2654435761); i += 1; }}
                t
            }};",
            processing(&format!(
                "let i = x.good[0].to_bits() as usize % {entries};
                 y.copy_from_slice(&x.deaf);
                 y[0] += 1e-20 * TABLE[i] as f32;"
            ))
        )
    };
    let passed = check(&table(16 * 1024)).unwrap();
    let bytes = passed.facts.sizes.tables;
    assert!((64 * 1024..70 * 1024).contains(&bytes), "{bytes}");
    assert_fails(&table(273 * 1024), "tables", "the limit is 1114112");
}

#[test]
fn weights_next_to_the_candidate_are_used_and_count_as_tables() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("candidate.rs");
    let gate_with = |weights: &[u8]| {
        fs::write(path.with_extension("weights"), weights).unwrap();
        gate_path(&path)
    };

    // Plays the deaf side only if every weight arrives.
    let body = "let i = x.good[0].to_bits() as usize % crate::WEIGHTS.len();
                assert!(crate::WEIGHTS.len() == 70_000 && crate::WEIGHTS[i] == (i % 251) as u8);
                y.copy_from_slice(&x.deaf);";
    fs::write(&path, processing(body)).unwrap();
    let weights: Vec<u8> = (0..70_000).map(|i| (i % 251) as u8).collect();
    let output = gate_with(&weights);
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(output.status.success(), "{output:?}");
    let tables: Vec<&str> = stdout.split(", ").collect();
    let tables: u32 = tables[1].split(' ').next().unwrap().parse().unwrap();
    assert!((70_000..72_000).contains(&tables), "{stdout}");
    assert_rejected(&gate_with(&weights[1..]), "rejected (run)");

    // Too many are refused even if nothing uses them.
    fs::write(&path, PLAIN_CROS).unwrap();
    assert!(gate_with(&vec![0; 1088 * 1024]).status.success());
    assert_rejected(&gate_with(&vec![0; 1088 * 1024 + 1]), "rejected (tables)");
}

#[test]
fn the_candidate_must_build_for_the_target() {
    // Fine on a 64-bit computer, but the Cortex-M has 32-bit addresses.
    let source = with("pub const N: usize = 1 << 40;");
    assert_fails(&source, "build", "overflow");
}

/// Plays one microphone at a fixed gain.
fn amplifying(microphone: &str, gain_db: f64) -> String {
    let gain = 10f64.powf(gain_db / 20.0);
    processing(&format!(
        "for n in 0..BLOCK {{ y[n] = (x.{microphone}[n] * {gain:?}).clamp(-1.0, 1.0); }}"
    ))
}

#[test]
fn a_program_that_whistles_is_rejected_on_a_measured_path_only() {
    // 6 dB weaker at this microphone than at the ear.
    let mut path = Feedback::load(None, 0.0).unwrap();
    path.responses.good_rear = vec![0.0, 0.5];
    for (gain_db, whistles) in [(3.0, false), (9.0, true)] {
        let source = amplifying("good_rear", gain_db);
        path.measured = false;
        let found = check_on(&source, &path).unwrap().facts.feedback_margin_db;
        assert!((found - (6.0 - gain_db)).abs() < 1.2, "{found}");
        path.measured = true;
        match check_on(&source, &path) {
            Ok(_) => assert!(!whistles),
            Err(Failure::Rejected { gate, detail }) => {
                assert!(
                    whistles && gate == "feedback" && detail.starts_with("whistles"),
                    "{detail}"
                );
            }
            Err(e) => panic!("{e:?}"),
        }
    }
    // The same gain on a microphone that hears little of the speaker is fine.
    assert!(check_on(&amplifying("deaf", 9.0), &path).is_ok());
}

#[test]
fn the_command_reads_a_measured_path() {
    let folder = tempfile::tempdir().unwrap();
    let candidate = folder.path().join("candidate.rs");
    fs::write(&candidate, amplifying("good", 9.0)).unwrap();
    let mut path = Feedback::load(None, 0.0).unwrap();
    let mut gate_on = |measured: bool, extra: &[&str]| {
        path.measured = measured;
        let file = folder.path().join("path.json");
        fs::write(&file, serde_json::to_string(&path).unwrap()).unwrap();
        Command::new(env!("CARGO_BIN_EXE_crosim"))
            .arg("gate")
            .arg(&candidate)
            .arg("--feedback")
            .arg(&file)
            .args(extra)
            .output()
            .unwrap()
    };
    let assumed = gate_on(false, &[]);
    let stdout = String::from_utf8_lossy(&assumed.stdout);
    assert!(
        assumed.status.success() && stdout.contains("whistles, by"),
        "{assumed:?}"
    );
    assert_rejected(&gate_on(true, &[]), "rejected (feedback): whistles");
    assert!(gate_on(true, &["--feedback-db", "-20"]).status.success());
}
