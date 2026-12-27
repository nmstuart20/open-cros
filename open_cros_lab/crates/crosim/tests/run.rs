//! Whole scenes through real candidates.

use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
};

use crosim::{
    catalog::{Source, Split},
    device::{CEILING_PA, FIXED_DELAY, gaussian},
    feedback::Feedback,
    run::{read_wav, write_wav},
    scene::{Inputs, generate},
    template::Template,
};
use rand_chacha::{ChaCha8Rng, rand_core::SeedableRng};

const SCENES: usize = 3;
const SAMPLES: usize = 48_000;
const MICS: [&str; 5] = ["good", "deaf", "good_rear", "deaf_rear", "center"];

fn lab(path: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .join(path)
}

/// A few scenes whose stems are noise at speech level.
struct Rendered {
    folder: tempfile::TempDir,
    hashes: Vec<String>,
}

impl Rendered {
    fn new() -> Self {
        let folder = tempfile::tempdir().unwrap();
        let template = Template::load(&lab("scenes/front_noise_deaf.toml")).unwrap();
        let source = |kind: &str| Source {
            path: format!("{kind}.wav"),
            kind: kind.into(),
            groups: vec![kind.into()],
            split: Split::Screen,
            sha256: String::new(),
            samples: 80_000,
            pitch_hz: None,
        };
        let sources = [source("speech"), source("babble")];
        let inputs = Inputs {
            split: Split::Screen,
            sources: &sources,
            head_sha256: "",
            mics_sha256: "",
            deaf_side: None,
        };

        let (mut lines, mut hashes) = (String::new(), Vec::new());
        for index in 0..SCENES {
            let manifest = generate(&template, index, &inputs).unwrap().0;
            let stems = folder.path().join("cache").join(manifest.hash());
            fs::create_dir_all(&stems).unwrap();
            let mut rng = ChaCha8Rng::seed_from_u64(index as u64);
            for sound in ["target", "noise"] {
                let mics = MICS.map(|mic| format!("mic_{mic}"));
                for place in ["ear_good".into()].iter().chain(&mics) {
                    let noise: Vec<f32> = (0..SAMPLES)
                        .map(|_| 0.04 * gaussian(&mut rng) as f32)
                        .collect();
                    write_wav(&stems.join(format!("{sound}_{place}.wav")), &noise).unwrap();
                }
            }
            lines += &(manifest.to_line() + "\n");
            hashes.push(manifest.hash());
        }
        fs::write(folder.path().join("scenes.jsonl"), lines).unwrap();
        Self { folder, hashes }
    }

    fn crosim(&self, command: &[&str], out: &str) -> Output {
        Command::new(env!("CARGO_BIN_EXE_crosim"))
            .args(command)
            .arg("--scenes")
            .arg(self.folder.path().join("scenes.jsonl"))
            .arg("--cache")
            .arg(self.folder.path().join("cache"))
            .arg("--out")
            .arg(self.folder.path().join(out))
            .output()
            .unwrap()
    }

    fn run(&self, candidate: &Path, out: &str) -> Vec<Vec<f32>> {
        let output = self.crosim(&["run", candidate.to_str().unwrap()], out);
        assert!(output.status.success(), "{output:?}");
        self.results(out)
    }

    fn unaided(&self) -> Vec<Vec<f32>> {
        let output = self.crosim(&["unaided"], "unaided");
        assert!(output.status.success(), "{output:?}");
        self.results("unaided")
    }

    fn results(&self, out: &str) -> Vec<Vec<f32>> {
        self.hashes
            .iter()
            .map(|hash| {
                let path = self.folder.path().join(out).join(format!("{hash}.wav"));
                read_wav(&path).unwrap()
            })
            .collect()
    }
}

#[test]
fn mute_equals_unaided_sample_for_sample() {
    let rendered = Rendered::new();
    let mute = rendered.run(&lab("candidates/b1_mute.rs"), "mute");
    assert_eq!(mute, rendered.unaided());
}

#[test]
fn plain_cros_adds_the_deaf_side_late_and_within_the_ceiling() {
    let rendered = Rendered::new();
    let unaided = rendered.unaided();
    let cros = lab("candidates/b2_plain_cros.rs");
    let aided = rendered.run(&cros, "one");
    assert_eq!(aided, rendered.run(&cros, "two"), "results must repeat");

    for (aided, unaided) in aided.iter().zip(&unaided) {
        assert_eq!(aided.len(), SAMPLES);
        assert_eq!(aided[..FIXED_DELAY], unaided[..FIXED_DELAY]);
        assert_ne!(aided[FIXED_DELAY..], unaided[FIXED_DELAY..]);
        for (a, u) in aided.iter().zip(unaided) {
            assert!((a - u).abs() <= CEILING_PA + 1e-6);
        }
    }
}

/// Plain CROS that plays this instead of the deaf side.
fn playing(sound: &str) -> String {
    let cros = fs::read_to_string(lab("candidates/b2_plain_cros.rs")).unwrap();
    let deaf = "self.gain * x.deaf[n]";
    assert!(cros.contains(deaf));
    cros.replace(deaf, sound)
}

impl Rendered {
    fn write(&self, name: &str, source: &str) -> PathBuf {
        let path = self.folder.path().join(format!("{name}.rs"));
        fs::write(&path, source).unwrap();
        path
    }

    fn stem(&self, scene: usize, name: &str) -> PathBuf {
        let folder = self.folder.path().join("cache").join(&self.hashes[scene]);
        folder.join(format!("{name}.wav"))
    }
}

#[test]
fn each_microphone_hears_its_own_stem() {
    let rendered = Rendered::new();
    let unaided = rendered.unaided();
    for mic in MICS {
        let path = rendered.write(mic, &playing(&format!("self.gain * x.{mic}[n]")));
        let ear = &rendered.run(&path, mic)[0];
        let played: Vec<f32> = ear.iter().zip(&unaided[0]).map(|(a, b)| a - b).collect();
        let likeness = MICS.map(|other| {
            let stem = read_wav(&rendered.stem(0, &format!("target_mic_{other}"))).unwrap();
            let sum = |a: &[f32], b: &[f32]| -> f32 { a.iter().zip(b).map(|(a, b)| a * b).sum() };
            let played = &played[FIXED_DELAY..];
            sum(played, &stem) / (sum(played, played) * sum(&stem, &stem)).sqrt()
        });
        for (other, likeness) in MICS.iter().zip(likeness) {
            assert_eq!(
                likeness > 0.3,
                *other == mic,
                "{mic} against {other}: {likeness}"
            );
        }
    }
}

#[test]
fn two_microphone_programs_and_scenes_still_work() {
    let rendered = Rendered::new();
    let cros = lab("candidates/b2_plain_cros.rs");
    let with_five = rendered.run(&cros, "five");
    // As rendered from a response file with two microphones.
    for scene in 0..SCENES {
        for sound in ["target", "noise"] {
            for mic in &MICS[2..] {
                fs::remove_file(rendered.stem(scene, &format!("{sound}_mic_{mic}"))).unwrap();
            }
        }
    }
    let output = rendered.crosim(&["run", cros.to_str().unwrap()], "two");
    assert!(String::from_utf8_lossy(&output.stdout).contains("have two microphones"));
    assert_eq!(rendered.results("two"), with_five);

    // One missing file is a fault, not a scene with two microphones.
    let rendered = Rendered::new();
    fs::remove_file(rendered.stem(0, "noise_mic_good_rear")).unwrap();
    let output = rendered.crosim(&["run", cros.to_str().unwrap()], "broken");
    assert_eq!(output.status.code(), Some(2), "{output:?}");
}

#[test]
fn a_program_that_whistles_only_in_scenes_is_rejected() {
    let rendered = Rendered::new();
    // Amplifies only what is louder than any of the gate's probes.
    let source = playing("x.good[n] * self.gain").replace(
        "for n in 0..BLOCK {",
        "let loud = x.good.iter().map(|x| x * x).sum::<f32>() > 1.6e-5;
         self.gain = if loud { 4.0 } else { 0.1 };
         for n in 0..BLOCK {",
    );
    let candidate = rendered.write("loud", &source);
    let path = rendered.folder.path().join("path.json");
    let mut feedback = Feedback::load(None, 0.0).unwrap();
    let mut run = |measured: bool, out: &str, extra: &[&str]| {
        feedback.measured = measured;
        fs::write(&path, serde_json::to_string(&feedback).unwrap()).unwrap();
        let command = ["run", candidate.to_str().unwrap(), "--feedback"];
        let command = [&command[..], &[path.to_str().unwrap()], extra].concat();
        rendered.crosim(&command, out)
    };
    let rejected = run(true, "measured", &[]);
    let stderr = String::from_utf8_lossy(&rejected.stderr);
    assert!(
        stderr.contains("rejected (feedback): whistles"),
        "{rejected:?}"
    );
    assert!(!rendered.folder.path().join("measured").exists());

    // On assumed values it is only reported, and heard only in the closed loop.
    assert!(run(false, "open", &[]).status.success());
    let facts = fs::read(rendered.folder.path().join("open/run.json")).unwrap();
    let facts: serde_json::Value = serde_json::from_slice(&facts).unwrap();
    assert!(
        facts["feedback_margin_db"].as_f64().unwrap() < 0.0,
        "{facts}"
    );
    assert_eq!(facts["feedback_measured"], false);
    assert!(run(false, "closed", &["--closed-loop"]).status.success());
    assert_ne!(rendered.results("open"), rendered.results("closed"));
}

#[test]
fn a_candidate_that_fails_in_a_scene_writes_nothing() {
    let rendered = Rendered::new();
    // Passes the half-second gate probes, then breaks later in the scene.
    let source = fs::read_to_string(lab("candidates/b2_plain_cros.rs"))
        .unwrap()
        .replace("gain: f32,", "gain: f32, blocks: u32,")
        .replace("gain: 1.0", "gain: 1.0, blocks: 0")
        .replace(
            "for n in 0..BLOCK {",
            "self.blocks += 1; if self.blocks > 1000 { self.gain = f32::NAN; } for n in 0..BLOCK {",
        );
    let candidate = rendered.folder.path().join("late.rs");
    fs::write(&candidate, source).unwrap();

    let output = rendered.crosim(&["run", candidate.to_str().unwrap()], "late");
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert_eq!(output.status.code(), Some(1), "{stderr}");
    assert!(stderr.contains("rejected (output)"), "{stderr}");
    assert!(!rendered.folder.path().join("late").exists());
}

/// Silent for longer than any of the gate's probes, then plays the deaf side `samples`
/// late, but only in blocks where `late` is true.
fn hiding(samples: usize, late: &str) -> String {
    format!(
        "use cros_abi::{{Block, Out, BLOCK}};
        pub struct Algo {{ line: [f32; {samples}], at: usize, blocks: u32 }}
        impl Algo {{
            pub const fn new() -> Self {{ Self {{ line: [0.0; {samples}], at: 0, blocks: 0 }} }}
            pub fn process(&mut self, x: &Block, y: &mut Out) {{
                self.blocks += 1;
                let late = {late};
                for n in 0..BLOCK {{
                    if self.blocks > 1000 {{
                        y[n] = if late {{ self.line[self.at] }} else {{ x.deaf[n] }};
                    }}
                    self.line[self.at] = x.deaf[n];
                    self.at = (self.at + 1) % {samples};
                }}
            }}
        }}"
    )
}

#[test]
fn delay_is_measured_in_scenes_if_the_probes_heard_nothing() {
    let rendered = Rendered::new();
    let folder = rendered.folder.path();
    let run = |source: &str, out: &str| {
        let candidate = folder.join(format!("{out}.rs"));
        fs::write(&candidate, source).unwrap();
        let output = rendered.crosim(&["run", candidate.to_str().unwrap()], out);
        let stdout = String::from_utf8_lossy(&output.stdout);
        assert!(stdout.contains("silent on every probe"), "{output:?}");
        output
    };
    let delay = |out: &str| {
        let facts = fs::read(folder.join(out).join("run.json")).unwrap();
        serde_json::from_slice::<serde_json::Value>(&facts).unwrap()["delay"].clone()
    };

    assert!(run(&hiding(32, "true"), "allowed").status.success());
    assert_eq!(delay("allowed"), 32);
    let mute = include_str!("../../../candidates/b1_mute.rs");
    assert!(run(mute, "mute").status.success());
    assert!(delay("mute").is_null());

    for (samples, late, expected) in [
        (33, "true", "adds 33 samples"),
        // Longer than the search range.
        (4000, "true", "does not follow"),
        // 0.1 s in every second.
        (40, "self.blocks % 1000 < 100", "adds 40 samples"),
    ] {
        let output = run(&hiding(samples, late), "late");
        let stderr = String::from_utf8_lossy(&output.stderr);
        assert_eq!(output.status.code(), Some(1), "{stderr}");
        assert!(stderr.contains("rejected (delay)"), "{stderr}");
        assert!(stderr.contains(expected), "{stderr}");
        assert!(!folder.join("late").exists());
    }
}

#[test]
fn scenes_that_were_not_rendered_are_a_tool_error() {
    let rendered = Rendered::new();
    fs::remove_dir_all(rendered.folder.path().join("cache")).unwrap();
    let output = rendered.crosim(&["unaided"], "out");
    assert_eq!(output.status.code(), Some(2), "{output:?}");
}

#[test]
fn the_oracle_adds_sound() {
    let rendered = Rendered::new();
    let output = rendered.crosim(&["oracle"], "oracle");
    assert!(output.status.success(), "{output:?}");
    assert_ne!(rendered.results("oracle"), rendered.unaided());
}

#[test]
fn report_compares_scored_runs() {
    let rendered = Rendered::new();
    let folder = rendered.folder.path();
    let write = |run: &str, version: u32, scores: [f64; SCENES]| {
        let scenes: serde_json::Map<String, serde_json::Value> = rendered
            .hashes
            .iter()
            .zip(scores)
            .map(|(hash, haspi)| (hash.clone(), serde_json::json!({ "haspi": haspi })))
            .collect();
        let text = serde_json::json!({ "settings": { "version": version }, "scenes": scenes });
        fs::create_dir_all(folder.join(run)).unwrap();
        fs::write(folder.join(run).join("scores.json"), text.to_string()).unwrap();
    };
    write("unaided", 1, [0.5, 0.5, 0.5]);
    write("mute", 1, [0.5, 0.5, 0.5]);
    write("cros", 1, [0.8, 0.5, 0.4]);
    write("old", 0, [0.8, 0.5, 0.4]);

    let report = |run: &str, format: &[&str]| {
        Command::new(env!("CARGO_BIN_EXE_crosim"))
            .arg("report")
            .arg(folder.join(run))
            .arg("--scenes")
            .arg(folder.join("scenes.jsonl"))
            .arg("--unaided")
            .arg(folder.join("unaided"))
            .arg("--o1")
            .arg(folder.join("cros"))
            .args(["--metrics", "haspi"])
            .args(format)
            .output()
            .unwrap()
    };
    let text = String::from_utf8(report("mute", &[]).stdout).unwrap();
    assert!(
        text.contains("| mute | +0.000 | +0.000 | 0% | +0.000 |"),
        "{text}"
    );
    // Mean 0.2 / 3, less half the worst scene's 0.1. O1 mutes that scene.
    let text = String::from_utf8(report("cros", &[]).stdout).unwrap();
    assert!(
        text.contains("| cros | +0.017 | +0.067 | 33% | +0.067 |"),
        "{text}"
    );
    assert!(
        text.contains("| O1 | +0.100 | +0.100 | 0% | +0.100 |"),
        "{text}"
    );
    assert!(
        text.contains("- -0.100: target front, babble deaf side"),
        "{text}"
    );
    // Nothing that would let an algorithm look a scene up.
    assert!(rendered.hashes.iter().all(|hash| !text.contains(hash)));

    let json = report("cros", &["--json"]).stdout;
    let json: serde_json::Value = serde_json::from_slice(&json).unwrap();
    assert_eq!(json[0]["run"], "cros");
    let haspi = &json[0]["metrics"]["haspi"];
    assert!((haspi["j"].as_f64().unwrap() - 0.05 / 3.0).abs() < 1e-9);
    assert_eq!(haspi["strata"][0]["stratum"], "front_noise_deaf");

    let old = report("old", &[]);
    assert_eq!(old.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&old.stderr).contains("different settings"));
}
