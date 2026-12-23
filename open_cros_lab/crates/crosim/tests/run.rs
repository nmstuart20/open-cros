//! Whole scenes through real candidates.

use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
};

use crosim::{
    catalog::{Source, Split},
    device::{CEILING_PA, FIXED_DELAY, gaussian},
    run::{read_wav, write_wav},
    scene::{Inputs, generate},
    template::Template,
};
use rand_chacha::{ChaCha8Rng, rand_core::SeedableRng};

const SCENES: usize = 3;
const SAMPLES: usize = 48_000;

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
        };
        let sources = [source("speech"), source("babble")];
        let inputs = Inputs {
            split: Split::Screen,
            sources: &sources,
            head_sha256: "",
            deaf_side: None,
        };

        let (mut lines, mut hashes) = (String::new(), Vec::new());
        for index in 0..SCENES {
            let manifest = generate(&template, index, &inputs).unwrap().0;
            let stems = folder.path().join("cache").join(manifest.hash());
            fs::create_dir_all(&stems).unwrap();
            let mut rng = ChaCha8Rng::seed_from_u64(index as u64);
            for name in ["target_good", "target_deaf", "noise_good", "noise_deaf"] {
                let noise: Vec<f32> = (0..SAMPLES)
                    .map(|_| 0.04 * gaussian(&mut rng) as f32)
                    .collect();
                write_wav(&stems.join(format!("{name}.wav")), &noise).unwrap();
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

#[test]
fn scenes_that_were_not_rendered_are_a_tool_error() {
    let rendered = Rendered::new();
    fs::remove_dir_all(rendered.folder.path().join("cache")).unwrap();
    let output = rendered.crosim(&["unaided"], "out");
    assert_eq!(output.status.code(), Some(2), "{output:?}");
}
