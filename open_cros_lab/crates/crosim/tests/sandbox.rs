//! Bad candidates in the real container (SPEC §10.2). Needs Podman and the image:
//!
//! ```sh
//! podman build -t open-cros-lab-sandbox .
//! cargo test --test sandbox -- --ignored
//! ```

use std::{fs, path::Path, time::Duration};

use crosim::{
    Failure,
    device::Signals,
    feedback::Feedback,
    gate::{self, Passed, Place},
    program::Program,
    sandbox::{IMAGE, Sandbox, container},
};

const LIMIT: Duration = Duration::from_secs(60);

fn check(program: &Program, place: Place) -> Result<Passed, Failure> {
    gate::check(program, place, &Feedback::load(None, 0.0).unwrap())
}

fn alike(signal: Vec<f32>) -> Signals {
    std::array::from_fn(|_| signal.clone())
}

fn candidate(name: &str) -> String {
    let folder = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../candidates");
    fs::read_to_string(folder.join(name)).unwrap()
}

/// Plain CROS with its `process` body replaced.
fn processing(body: &str) -> String {
    let source = candidate("b2_plain_cros.rs");
    let start = source.find("        for n in").unwrap();
    let end = source.find("    }\n}\n// EVOLVE-BLOCK-END").unwrap();
    format!("{}{body}\n{}", &source[..start], &source[end..])
}

#[track_caller]
fn assert_rejected<T>(result: Result<T, Failure>, expected_gate: &str, expected: &str) {
    match result {
        Err(Failure::Rejected { gate, detail }) => {
            assert_eq!(gate, expected_gate, "{detail}");
            assert!(detail.contains(expected), "{detail}");
        }
        Err(Failure::Tool(e)) => panic!("expected a rejection, got an error: {e:#}"),
        Ok(_) => panic!("expected a rejection"),
    }
}

#[test]
#[ignore = "needs the sandbox image"]
fn baselines_sound_the_same_in_the_sandbox() {
    // Any repeatable signal will do. This one has bursts, so that the gates move.
    let signal = |step: u32, level: f32| -> Vec<f32> {
        let mut state = 1u32;
        (0..32_000)
            .map(|n: u32| {
                state = state.wrapping_mul(1_664_525).wrapping_add(step);
                let loud = if (n / 4000).is_multiple_of(2) {
                    1.0
                } else {
                    0.1
                };
                level * loud * (state as i32 as f32 / i32::MAX as f32)
            })
            .collect()
    };
    let steps = [1_013_904_223, 12_345, 777, 99_991, 31_337];
    let mics = steps.map(|step| signal(step, 0.003));
    let feedback = Feedback::load(None, 0.0).unwrap();
    for name in [
        "b1_mute.rs",
        "b2_plain_cros.rs",
        "b4_tuned_gate.rs",
        "b5_band_gate.rs",
    ] {
        let source = candidate(name);
        let here = check(&source.as_str().into(), Place::Here).unwrap();
        let there = check(&source.as_str().into(), Place::Sandbox).unwrap();
        assert_eq!(here.facts.delay, there.facts.delay, "{name}");
        assert_eq!(here.facts.sizes, there.facts.sizes, "{name}");
        assert!(there.facts.instructions_per_block.unwrap() > 0, "{name}");

        let margins = [
            here.facts.feedback_margin_db,
            there.facts.feedback_margin_db,
        ];
        assert!((margins[0] - margins[1]).abs() < 1.0, "{name}: {margins:?}");
        for feedback in [None, Some(&feedback)] {
            let [here, there] = [&here, &there].map(|passed| match feedback {
                None => passed.candidate.play(&mics).unwrap(),
                Some(feedback) => passed.candidate.play_with(&mics, feedback).unwrap(),
            });
            let differences = here.iter().zip(&there).map(|(a, b)| (a - b).abs());
            let largest = differences.fold(0.0, f32::max);
            assert!(largest < 1e-7, "{name} differs by {largest}");
        }
    }
}

#[test]
#[ignore = "needs the sandbox image"]
fn weights_arrive_in_the_sandbox() {
    let mut program = Program::from(
        processing(
            "y.fill(f32::from_le_bytes([
                 crate::WEIGHTS[0], crate::WEIGHTS[1], crate::WEIGHTS[2], crate::WEIGHTS[3],
             ]));",
        )
        .as_str(),
    );
    program.weights = 0.25f32.to_le_bytes().to_vec();
    let sandbox = Sandbox::start(&program, LIMIT).unwrap();
    assert_eq!(
        sandbox.play(&alike(vec![0.0; 16]), None).unwrap(),
        [0.25; 16]
    );
}

#[test]
#[ignore = "needs the sandbox image"]
fn files_on_this_computer_do_not_exist_inside() {
    // Straight to the build: the lint would stop this first.
    let file = tempfile::NamedTempFile::new().unwrap();
    let source = format!(
        "{}\npub const S: &str = include_str!({:?});",
        candidate("b2_plain_cros.rs"),
        file.path()
    );
    assert_rejected(
        Sandbox::start(&source.as_str().into(), LIMIT),
        "build",
        "couldn't read",
    );
}

#[test]
#[ignore = "needs the sandbox image"]
fn the_container_has_no_network_and_no_place_to_write() {
    let shell = |script: &str| {
        let output = container()
            .args(["--entrypoint=/bin/sh", IMAGE, "-c", script])
            .output()
            .unwrap();
        String::from_utf8(output.stdout).unwrap()
    };
    assert_eq!(shell("ls /sys/class/net").trim(), "lo");
    assert_eq!(shell("id -u").trim(), "65534");
    assert_eq!(
        shell(
            "for d in / /lab /usr/local/cargo /home /var /dev/shm; do touch $d/x && echo $d; done"
        ),
        ""
    );
    assert_eq!(
        shell("grep CapEff /proc/self/status | cut -f2").trim(),
        "0".repeat(16)
    );
    assert_eq!(
        shell("cat /sys/fs/cgroup/memory.max").trim(),
        (1536 << 20).to_string()
    );
}

#[test]
#[ignore = "needs the sandbox image"]
fn compiling_forever_or_without_bound_is_a_rejection() {
    let with = |extra: &str| format!("{}\n{extra}\n", candidate("b2_plain_cros.rs"));
    let endless = with(
        "#[allow(long_running_const_eval)] pub const N: u32 = { let mut n = 0u32; loop { n ^= 1; } };",
    );
    let short = Duration::from_secs(5);
    assert_rejected(
        Sandbox::start(&endless.as_str().into(), short),
        "build",
        "did not finish",
    );

    // 3 GiB in a container with 1.5.
    let huge =
        with("const BIG: [u8; 3 << 30] = [1; 3 << 30]; pub const N: u8 = BIG[BIG[7] as usize];");
    assert_rejected(Sandbox::start(&huge.as_str().into(), LIMIT), "build", "");
}

#[test]
#[ignore = "needs the sandbox image"]
fn bad_behavior_is_a_rejection_and_not_an_error() {
    let check = |body: &str| check(&processing(body).as_str().into(), Place::Sandbox);
    assert_rejected(check("y.fill(f32::NAN);"), "output", "NaN");
    assert_rejected(check("y.fill(1.001);"), "output", "outside");
    assert_rejected(check("panic!(\"on purpose\")"), "run", "on purpose");
    assert_rejected(
        check(
            "let big = core::hint::black_box([1u8; 200 * 1024]);
             y[0] = big[self.gain as usize] as f32;",
        ),
        "run",
        "crashed",
    );
    assert_rejected(
        check("loop { core::hint::spin_loop(); }"),
        "run",
        "did not finish",
    );
}

#[test]
#[ignore = "needs the sandbox image"]
fn one_crash_does_not_stop_the_other_signals() {
    // Crashes only on loud input, while other threads play quiet input.
    let source = processing("assert!(x.deaf[0] < 0.5, \"too loud\"); y.copy_from_slice(&x.deaf);");
    let sandbox = Sandbox::start(&source.as_str().into(), LIMIT).unwrap();
    std::thread::scope(|scope| {
        for level in [0.1, 0.9, 0.2, 0.9, 0.3, 0.9, 0.4, 0.1] {
            let sandbox = &sandbox;
            scope.spawn(move || {
                let input = vec![level; 48_000];
                let result = sandbox.play(&alike(input.clone()), None);
                if level < 0.5 {
                    assert_eq!(result.unwrap(), input);
                } else {
                    assert_rejected(result, "run", "too loud");
                }
            });
        }
    });
}
