//! Scene generation, from templates and recordings to manifests.

use std::{
    collections::HashSet,
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
};

use crosim::{
    catalog::{self, Source, Split},
    scene::{Inputs, Manifest, generate, share},
    template::{Side, Template},
};

const SPEC_EXAMPLE: &str = r#"
schema = 1
name = "restaurant-small"
seed = 1001
count = 32
duration_s = 3.0
sample_rate = 16000

[listener]
deaf_side = "left"           # generator can mirror scenes
position_m = [3.0, 2.5, 1.2]

[room]
size_m = { min = [4.0, 3.5, 2.5], max = [9.0, 7.0, 3.5] }
rt60_s = [0.25, 0.8]

[target]
stratum = "front_noise_deaf"
azimuth_deg = [-30.0, 30.0]  # 0 = front, positive = left
distance_m = [0.8, 2.0]
level_db_spl = [60.0, 68.0]

[[noise]]
kind = "babble"
azimuth_deg = [60.0, 120.0]
distance_m = [1.0, 3.0]

[mix]
snr_db = [-6.0, 9.0]         # defined at head center, before head shadow
"#;

fn template() -> Template {
    Template::parse(SPEC_EXAMPLE).unwrap()
}

fn source(path: &str, kind: &str, group: &str, split: Split) -> Source {
    Source {
        path: path.into(),
        kind: kind.into(),
        groups: vec![group.into()],
        split,
        sha256: format!("sha-{path}"),
        samples: 80_000,
        pitch_hz: None,
    }
}

fn sources() -> Vec<Source> {
    vec![
        source("a.wav", "speech", "talker-a", Split::Screen),
        source("b.wav", "speech", "talker-b", Split::Screen),
        source("n.wav", "babble", "cafe", Split::Screen),
        source("c.wav", "speech", "talker-c", Split::Rank),
        source("m.wav", "babble", "bar", Split::Rank),
    ]
}

fn inputs(sources: &[Source]) -> Inputs<'_> {
    Inputs {
        split: Split::Screen,
        sources,
        head_sha256: "head",
        mics_sha256: "mics",
        deaf_side: None,
    }
}

fn scene(template: &Template, index: usize, inputs: &Inputs) -> Manifest {
    generate(template, index, inputs).unwrap().0
}

/// Fails if scenes stop being reproducible, including on another platform. If
/// the change is deliberate, every stored score is out of date.
#[test]
fn the_same_inputs_always_give_this_hash() {
    let sources = sources();
    assert_eq!(
        scene(&template(), 0, &inputs(&sources)).hash(),
        "21eb7ed3a86f1601b7dd6eb72d4eb217200d558f357c93647790417ea60f890e"
    );
}

#[test]
fn changing_any_input_changes_the_hash() {
    let base_sources = sources();
    let base = scene(&template(), 0, &inputs(&base_sources)).hash();
    let mut hashes = HashSet::from([base]);
    let mut is_new = |what: &str, hash: String| assert!(hashes.insert(hash), "{what}");

    for (what, from, to) in [
        ("name", "restaurant-small", "restaurant-tiny"),
        ("seed", "seed = 1001", "seed = 1002"),
        ("duration", "duration_s = 3.0", "duration_s = 2.0"),
        ("listener", "[3.0, 2.5, 1.2]", "[3.0, 2.5, 1.3]"),
        ("room", "max = [9.0,", "max = [8.0,"),
        ("rt60", "[0.25, 0.8]", "[0.25, 0.7]"),
        ("target place", "[0.8, 2.0]", "[0.8, 1.9]"),
        ("level", "[60.0, 68.0]", "[60.0, 69.0]"),
        ("noise place", "[1.0, 3.0]", "[1.0, 2.9]"),
        ("snr", "[-6.0, 9.0]", "[-6.0, 8.0]"),
    ] {
        let text = SPEC_EXAMPLE.replace(from, to);
        assert_ne!(text, SPEC_EXAMPLE, "{what}");
        let template = Template::parse(&text).unwrap();
        is_new(what, scene(&template, 0, &inputs(&base_sources)).hash());
    }

    is_new(
        "index",
        scene(&template(), 1, &inputs(&base_sources)).hash(),
    );

    let mut other_head = inputs(&base_sources);
    other_head.head_sha256 = "other";
    is_new("head", scene(&template(), 0, &other_head).hash());

    let mut other_mics = inputs(&base_sources);
    other_mics.mics_sha256 = "other";
    is_new("microphones", scene(&template(), 0, &other_mics).hash());

    let mut other_split = inputs(&base_sources);
    other_split.split = Split::Rank;
    is_new("split", scene(&template(), 0, &other_split).hash());

    for kind in ["speech", "babble"] {
        let mut changed = sources();
        for s in changed.iter_mut().filter(|s| s.kind == kind) {
            s.sha256 += "-edited";
        }
        is_new(kind, scene(&template(), 0, &inputs(&changed)).hash());
    }

    let mut other_renderer = scene(&template(), 0, &inputs(&base_sources));
    other_renderer.renderer_version += 1;
    is_new("renderer version", other_renderer.hash());
}

#[test]
fn scenes_stay_inside_the_room_and_the_template() {
    let sources = sources();
    for index in 0..500 {
        let s = scene(&template(), index, &inputs(&sources));
        assert!((-30.0..=30.0).contains(&s.target.azimuth_deg));
        assert!((0.8..=2.0).contains(&s.target.distance_m));
        assert!((-6.0..=9.0).contains(&s.snr_db));
        assert!((0.25..=0.8).contains(&s.rt60_s));
        for p in [s.listener_m, s.target.position_m, s.noise[0].position_m] {
            for (x, size) in p.into_iter().zip(s.room_m) {
                assert!(x > 0.0 && x < size, "{s:?}");
            }
        }
        // Positive azimuth is left, and left is +y.
        assert!(s.noise[0].position_m[1] > s.listener_m[1]);
        assert!(s.target.position_m[0] > s.listener_m[0]);
        for placed in s.noise.iter().chain([&s.target]) {
            assert!(placed.start_sample + s.samples <= 80_000);
        }
    }
}

#[test]
fn only_the_requested_split_is_used() {
    let sources = sources();
    for index in 0..50 {
        let s = scene(&template(), index, &inputs(&sources));
        assert!(["a.wav", "b.wav"].contains(&s.target.path.as_str()));
        assert_eq!(s.noise[0].path, "n.wav");
    }
}

#[test]
fn the_target_talker_is_never_in_the_noise() {
    let mut sources = sources();
    sources.push(source("mix.wav", "babble", "talker-a", Split::Screen));
    let mut used = false;
    for index in 0..100 {
        let s = scene(&template(), index, &inputs(&sources));
        assert!(!(s.target.path == "a.wav" && s.noise[0].path == "mix.wav"));
        used |= s.noise[0].path == "mix.wav";
    }
    assert!(used, "mix.wav should still be used with the other talker");
}

#[test]
fn mirroring_flips_the_scene_and_nothing_else() {
    let sources = sources();
    let mut mirrored = inputs(&sources);
    mirrored.deaf_side = Some(Side::Right);
    let left = scene(&template(), 3, &inputs(&sources));
    let right = scene(&template(), 3, &mirrored);

    assert_eq!(right.deaf_side, Side::Right);
    assert_eq!(right.noise[0].azimuth_deg, -left.noise[0].azimuth_deg);
    let (l, r) = (left.noise[0].position_m, right.noise[0].position_m);
    assert_eq!(l[0], r[0]);
    assert!((l[1] + r[1] - left.room_m[1]).abs() < 0.0021);
    assert_eq!(
        (left.room_m, left.snr_db, left.target.path),
        (right.room_m, right.snr_db, right.target.path)
    );
}

#[test]
fn impossible_scenes_are_errors() {
    let sources = sources();
    let far = SPEC_EXAMPLE.replace("[1.0, 3.0]", "[50.0, 60.0]");
    let error = generate(&Template::parse(&far).unwrap(), 0, &inputs(&sources)).unwrap_err();
    assert!(error.to_string().contains("no scene fits"), "{error}");

    let long = SPEC_EXAMPLE.replace("duration_s = 3.0", "duration_s = 30.0");
    let error = generate(&Template::parse(&long).unwrap(), 0, &inputs(&sources)).unwrap_err();
    assert!(error.to_string().contains("no `speech` source"), "{error}");
}

#[test]
fn bad_templates_are_rejected() {
    for (from, to, expected) in [
        ("schema = 1", "schema = 2", "schema"),
        ("seed = 1001", "sede = 1001", "sede"),
        ("[-6.0, 9.0]", "[9.0, -6.0]", "mix.snr_db"),
        ("[-6.0, 9.0]", "[nan, 9.0]", "mix.snr_db"),
        ("sample_rate = 16000", "sample_rate = 44100", "sample_rate"),
        ("\"babble\"", "\"speech\"", "ambiguous"),
        // Noise on the good side, still labelled as deaf-side noise.
        ("[60.0, 120.0]", "[-120.0, -60.0]", "FrontNoiseDeaf needs"),
        ("\"left\"", "\"right\"", "FrontNoiseDeaf needs"),
        (
            "\"front_noise_deaf\"",
            "\"front_quiet\"",
            "FrontQuiet needs",
        ),
    ] {
        let text = SPEC_EXAMPLE.replace(from, to);
        assert_ne!(text, SPEC_EXAMPLE);
        let error = Template::parse(&text).unwrap_err().to_string();
        assert!(error.contains(expected), "{to}: {error}");
    }
}

fn cocktail(name: &str) -> Template {
    let scenes = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../scenes");
    Template::load(&scenes.join(format!("{name}.toml"))).unwrap()
}

/// Four target talkers and five rivals, 1 semitone apart.
fn voices() -> Vec<Source> {
    let mut sources = vec![source("n.wav", "babble", "cafe", Split::Screen)];
    for i in 0..9 {
        let kind = if i < 4 { "speech" } else { "rival" };
        let mut voice = source(&format!("v{i}.wav"), kind, &format!("v{i}"), Split::Screen);
        voice.samples = 200_000;
        voice.pitch_hz = Some(100.0 * 2f64.powf(f64::from(i) / 12.0));
        sources.push(voice);
    }
    sources[0].samples = 200_000;
    sources
}

/// The rule that says who the target is (SPEC §4.6), on either deaf side.
#[test]
fn rivals_keep_away_from_the_front_and_are_different_people() {
    let sources = voices();
    for name in [
        "cocktail_deaf",
        "cocktail_good",
        "cocktail_around",
        "cocktail_turns",
    ] {
        let mut counts = HashSet::new();
        for (index, side) in (0..200).flat_map(|i| [(i, Side::Left), (i, Side::Right)]) {
            let mut inputs = inputs(&sources);
            inputs.deaf_side = Some(side);
            let s = scene(&cocktail(name), index, &inputs);
            let targets: Vec<_> = s.more_targets.iter().chain([&s.target]).collect();
            assert!(targets.iter().all(|t| t.azimuth_deg.abs() <= 30.0));

            let rivals: Vec<_> = s.noise.iter().filter(|n| n.kind == "rival").collect();
            assert!(rivals.iter().all(|r| {
                let toward_deaf = r.azimuth_deg * if side == Side::Left { 1.0 } else { -1.0 };
                (60.0..=180.0).contains(&r.azimuth_deg.abs())
                    && (name != "cocktail_deaf" || toward_deaf > 0.0)
                    && (name != "cocktail_good" || toward_deaf < 0.0)
            }));
            let people: HashSet<&str> = rivals.iter().map(|r| r.path.as_str()).collect();
            assert_eq!(people.len(), rivals.len());
            assert!(targets.iter().all(|t| !people.contains(t.path.as_str())));
            counts.insert(rivals.len());

            let voice = |path: &str| path[1..2].parse::<i32>().unwrap();
            let closest = targets
                .iter()
                .flat_map(|t| rivals.iter().map(|r| voice(&r.path) - voice(&t.path)))
                .map(i32::abs)
                .min();
            assert_eq!(s.pitch_gap, closest.map(f64::from));
        }
        let expected = if name == "cocktail_around" { 3 } else { 1 };
        assert_eq!(counts.len(), expected, "{name}");
    }
}

/// `snr_db` is against all noise, but the template sets it against each rival.
#[test]
fn several_rivals_add_up() {
    let sources = voices();
    for index in 0..50 {
        let s = scene(&cocktail("cocktail_around"), index, &inputs(&sources));
        let rivals = s.noise.iter().filter(|n| n.kind == "rival").count() as f64;
        assert!(
            s.noise
                .iter()
                .all(|n| (n.kind == "babble") == (n.level_db == Some(-10.0)))
        );
        let total = 10.0 * (rivals + 3.0 * 0.1).log10();
        assert!((s.rival_snr_db.unwrap() - s.snr_db - total).abs() < 0.0011);
    }
}

#[test]
fn partners_take_turns_and_carry_on_where_they_stopped() {
    let sources = voices();
    let mut starts_left = 0;
    for index in 0..100 {
        let s = scene(&cocktail("cocktail_turns"), index, &inputs(&sources));
        let [second, third] = s.more_targets.as_slice() else {
            panic!("{s:?}")
        };
        assert_eq!(s.target.path, third.path);
        assert_ne!(s.target.path, second.path);
        assert_eq!(s.target.position_m, third.position_m);
        assert!(s.target.azimuth_deg * second.azimuth_deg < 0.0);
        starts_left += usize::from(s.target.azimuth_deg > 0.0);

        let spans = [&s.target, second, third].map(|t| t.span.unwrap());
        assert_eq!((spans[0][0], spans[2][1]), (0, s.samples));
        assert_eq!(spans[1][0] - spans[0][1], 3200);
        assert!(
            spans
                .iter()
                .all(|[a, b]| (36_000..70_000).contains(&(b - a)))
        );
        let first_turn = spans[0][1] - spans[0][0];
        assert_eq!(third.start_sample, s.target.start_sample + first_turn);
        assert!(third.start_sample + spans[2][1] - spans[2][0] <= 200_000);
    }
    assert!((30..70).contains(&starts_left), "{starts_left}");
}

#[test]
fn a_rival_needs_a_rule_that_tells_it_from_the_target() {
    let read = |name: &str| {
        let scenes = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../scenes");
        fs::read_to_string(scenes.join(format!("{name}.toml"))).unwrap()
    };
    for (name, from, to, expected) in [
        (
            "cocktail_deaf",
            "[60.0, 120.0]",
            "[50.0, 120.0]",
            "60 degrees",
        ),
        (
            "cocktail_deaf",
            "[60.0, 120.0]",
            "[-120.0, -60.0]",
            "deaf side",
        ),
        (
            "cocktail_deaf",
            "\"cocktail_deaf\"",
            "\"front_noise_deaf\"",
            "ambiguous",
        ),
        ("cocktail_around", "[2, 4]", "[1, 1]", "several rivals"),
        ("cocktail_around", "[2, 4]", "[4, 2]", "noise.count"),
        (
            "cocktail_turns",
            "[-30.0, -10.0]",
            "[-90.0, -10.0]",
            "in front",
        ),
        ("cocktail_turns", "turns = 3", "turns = 1", "partner.turns"),
    ] {
        let text = read(name);
        // The first is the azimuth of the target in some, so change only the last.
        let at = text.rfind(from).unwrap();
        let text = format!("{}{to}{}", &text[..at], &text[at + from.len()..]);
        let error = Template::parse(&text).unwrap_err().to_string();
        assert!(error.contains(expected), "{to}: {error}");
    }

    let mut sources = voices();
    sources.iter_mut().for_each(|s| s.pitch_hz = None);
    let error = generate(&cocktail("cocktail_deaf"), 0, &inputs(&sources)).unwrap_err();
    assert!(error.to_string().contains("no pitch_hz"), "{error}");
}

#[test]
fn counts_are_shared_evenly() {
    let shares: Vec<usize> = (0..7).map(|i| share(64, 7, i)).collect();
    assert_eq!(shares, [10, 9, 9, 9, 9, 9, 9]);
}

/// A folder with real WAV files, a catalog and a stand-in head file.
struct Data(tempfile::TempDir);

impl Data {
    fn new() -> Self {
        let data = Self(tempfile::tempdir().unwrap());
        for (seed, name) in ["a", "b", "c", "n", "r1", "r2", "r3", "r4"]
            .into_iter()
            .enumerate()
        {
            data.wav(name, seed as i16, 16_000);
        }
        fs::write(data.path("head.sofa"), "stand-in").unwrap();
        data.catalog(&[
            ("a", "speech", "talker-a", "screen"),
            ("b", "speech", "talker-b", "rank"),
            ("c", "speech", "talker-c", "screen"),
            ("n", "babble", "cafe", "screen"),
            ("r1", "rival", "rival-1", "screen"),
            ("r2", "rival", "rival-2", "screen"),
            ("r3", "rival", "rival-3", "screen"),
            ("r4", "rival", "rival-4", "screen"),
        ]);
        data
    }

    fn path(&self, name: &str) -> PathBuf {
        self.0.path().join(name)
    }

    fn wav(&self, name: &str, value: i16, sample_rate: u32) {
        let spec = hound::WavSpec {
            channels: 1,
            sample_rate,
            bits_per_sample: 16,
            sample_format: hound::SampleFormat::Int,
        };
        let path = self.path(&format!("{name}.wav"));
        let mut writer = hound::WavWriter::create(path, spec).unwrap();
        for _ in 0..160_000 {
            writer.write_sample(value).unwrap();
        }
        writer.finalize().unwrap();
    }

    fn catalog(&self, entries: &[(&str, &str, &str, &str)]) {
        let text: String = entries
            .iter()
            .map(|(name, kind, group, split)| {
                format!(
                    "[[source]]\npath = \"{name}.wav\"\nkind = \"{kind}\"\n\
                     groups = [\"{group}\"]\nsplit = \"{split}\"\npitch_hz = 120.0\n"
                )
            })
            .collect();
        fs::write(self.path("sources.toml"), text).unwrap();
    }

    fn load(&self) -> Result<Vec<Source>, String> {
        catalog::load(&self.path("sources.toml")).map_err(|e| format!("{e:#}"))
    }

    fn run(&self, out: &str) -> Output {
        let scenes = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../scenes");
        let mut templates: Vec<PathBuf> = fs::read_dir(scenes)
            .unwrap()
            .map(|entry| entry.unwrap().path())
            .collect();
        templates.sort();
        Command::new(env!("CARGO_BIN_EXE_crosim"))
            .args(["gen", "--split", "screen", "--count", "99"])
            .arg("--sources")
            .arg(self.path("sources.toml"))
            .arg("--head")
            .arg(self.path("head.sofa"))
            .arg("--mics")
            .arg(self.path("head.sofa"))
            .arg("--out")
            .arg(self.path(out))
            .args(templates)
            .output()
            .unwrap()
    }
}

#[test]
fn checked_in_templates_cover_every_stratum_and_repeat_exactly() {
    let data = Data::new();
    for out in ["one.jsonl", "two.jsonl"] {
        let output = data.run(out);
        assert!(output.status.success(), "{output:?}");
        // The templates promise that nothing is squeezed to fit the room.
        let log = String::from_utf8(output.stdout).unwrap();
        assert_eq!(log.matches("100% of draws fit").count(), 11, "{log}");
    }

    let text = fs::read_to_string(data.path("one.jsonl")).unwrap();
    assert_eq!(text, fs::read_to_string(data.path("two.jsonl")).unwrap());

    let lines: HashSet<&str> = text.lines().collect();
    assert_eq!(lines.len(), 99);
    let strata: HashSet<String> = lines
        .iter()
        .map(|line| {
            let scene: serde_json::Value = serde_json::from_str(line).unwrap();
            scene["stratum"].to_string()
        })
        .collect();
    assert_eq!(strata.len(), 11);
}

#[test]
fn editing_a_recording_changes_its_hash() {
    let data = Data::new();
    let before = data.load().unwrap();
    data.wav("a", 99, 16_000);
    let after = data.load().unwrap();
    assert_ne!(before[0].sha256, after[0].sha256);
    assert_eq!(before[1].sha256, after[1].sha256);
}

#[test]
fn splits_cannot_share_talkers_or_audio() {
    let data = Data::new();
    data.catalog(&[
        ("a", "speech", "same", "screen"),
        ("b", "speech", "same", "holdout"),
    ]);
    assert!(data.load().unwrap_err().contains("across splits"));

    // The same recording under another name.
    fs::copy(data.path("a.wav"), data.path("copy.wav")).unwrap();
    data.catalog(&[
        ("a", "speech", "x", "screen"),
        ("copy", "speech", "y", "holdout"),
    ]);
    assert!(data.load().unwrap_err().contains("across splits"));
}

#[test]
fn unusable_recordings_are_rejected() {
    let data = Data::new();
    data.wav("a", 1, 44_100);
    assert!(
        data.load()
            .unwrap_err()
            .contains("must be mono at 16000 Hz")
    );

    fs::remove_file(data.path("a.wav")).unwrap();
    let output = data.run("out.jsonl");
    assert_eq!(output.status.code(), Some(2), "{output:?}");
    assert!(!data.path("out.jsonl").exists());
}
