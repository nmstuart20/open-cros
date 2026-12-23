//! Expands templates into fully resolved scenes.
//!
//! A manifest is one line of JSON and names everything the renderer needs,
//! including the hash of each input file. The scene hash is the SHA-256 of that
//! line, so changing any input changes the hash.

use anyhow::{Context, Result, bail, ensure};
use rand_chacha::{
    ChaCha8Rng,
    rand_core::{Rng, SeedableRng},
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::{
    catalog::{Source, Split, sha256_hex},
    template::{Point, RIVAL, Range, SPEECH, Side, Stratum, Template},
};

/// Raise this whenever the renderer would produce different audio from the same
/// manifest. The renderer must refuse any other version.
pub const RENDERER_VERSION: u32 = 2;

/// Closest that a source or the listener may be to a wall, floor or ceiling.
const WALL_MARGIN_M: f64 = 0.2;

const MAX_DRAWS: usize = 10_000;

/// Silence between two turns of a conversation.
const TURN_GAP_S: f64 = 0.2;
/// The longest turn may be this many times as long as the shortest.
const TURN_SPREAD: f64 = 1.5;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Manifest {
    pub schema: u32,
    pub renderer_version: u32,
    pub split: Split,
    pub template: String,
    pub index: usize,
    pub stratum: Stratum,
    /// For any random draw made after this point, such as mic self-noise.
    pub seed: u32,
    pub sample_rate: u32,
    pub samples: u64,
    /// What the ears hear.
    pub head_sha256: String,
    /// What the microphones hear. The same file as the head puts them at the ears.
    pub mics_sha256: String,
    pub deaf_side: Side,
    pub listener_m: Point,
    pub room_m: Point,
    pub rt60_s: f64,
    pub target: Placed,
    /// Later turns of the same conversation.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub more_targets: Vec<Placed>,
    pub target_level_db_spl: f64,
    pub noise: Vec<Placed>,
    /// Target against all noise together.
    pub snr_db: f64,
    /// Target against each rival talker.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rival_snr_db: Option<f64>,
    /// Between the most similar target and rival voices, in semitones.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pitch_gap: Option<f64>,
}

/// One recording at one place in the room.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Placed {
    pub kind: String,
    pub path: String,
    pub sha256: String,
    pub start_sample: u64,
    /// 0 is straight ahead and positive is left.
    pub azimuth_deg: f64,
    pub distance_m: f64,
    pub position_m: Point,
    /// The part of the scene in which it is heard, `[first, end]` in samples. The whole
    /// scene if missing.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub span: Option<[u64; 2]>,
    /// Level compared with the other noise sources. 0 if missing.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub level_db: Option<f64>,
}

impl Manifest {
    pub fn to_line(&self) -> String {
        serde_json::to_string(self).expect("a manifest is always valid JSON")
    }

    pub fn hash(&self) -> String {
        sha256_hex(self.to_line().as_bytes())
    }
}

/// Everything besides the template that shapes a scene.
pub struct Inputs<'a> {
    pub split: Split,
    pub sources: &'a [Source],
    pub head_sha256: &'a str,
    pub mics_sha256: &'a str,
    /// Mirrors the scene if this differs from the template's deaf side.
    pub deaf_side: Option<Side>,
}

/// Returns the scene and how many draws it took to find one that fits.
///
/// Scene `index` does not depend on how many scenes are generated.
pub fn generate(template: &Template, index: usize, inputs: &Inputs) -> Result<(Manifest, usize)> {
    let mut rng = scene_rng(template, index, inputs.split);
    let seed = rng.next_u32();

    let mut draws = 1;
    let layout = loop {
        if let Some(layout) = Layout::draw(template, inputs.deaf_side, &mut rng) {
            break layout;
        }
        if draws == MAX_DRAWS {
            bail!(
                "template {}: no scene fits in the room after {MAX_DRAWS} draws",
                template.name
            );
        }
        draws += 1;
    };

    let samples = (template.duration_s * f64::from(template.sample_rate)).round() as u64;
    // Draws a recording of `length` samples of `kind` from none of the `avoid` groups.
    let mut pick = |kind: &str, avoid: &[String], length: u64, place: &Place| -> Result<_> {
        let choices: Vec<&Source> = inputs
            .sources
            .iter()
            .filter(|s| s.split == inputs.split && s.kind == kind && s.samples >= length)
            .filter(|s| !s.groups.iter().any(|g| avoid.contains(g)))
            .collect();
        ensure!(
            !choices.is_empty(),
            "template {}: no `{kind}` source in split {:?} is at least {} s long and unused",
            template.name,
            inputs.split,
            length as f64 / f64::from(template.sample_rate)
        );
        let source = choices[below(&mut rng, choices.len() as u64) as usize];
        let start = below(&mut rng, source.samples - length + 1);
        Ok((place.with(kind, source, start), source))
    };

    // The target talker must not also be heard in the noise.
    let spans = &layout.turns;
    let mut voices = Vec::new();
    let mut targets: Vec<Placed> = Vec::new();
    if let Some(partner) = &layout.partner {
        let mut talkers: Vec<String> = Vec::new();
        for (talker, place) in [&layout.target, partner].into_iter().enumerate() {
            let mine = || spans.iter().skip(talker).step_by(2);
            let length = mine().map(|[first, end]| end - first).sum();
            let (first, source) = pick(SPEECH, &talkers, length, place)?;
            talkers.extend(source.groups.iter().cloned());
            voices.push(source);
            // Each turn goes on where the talker's last one stopped.
            let mut start = first.start_sample;
            for &[begin, end] in mine() {
                targets.push(Placed {
                    start_sample: start,
                    span: Some([begin, end]),
                    ..first.clone()
                });
                start += end - begin;
            }
        }
        targets.sort_by_key(|t| t.span);
    } else {
        let (target, source) = pick(SPEECH, &[], samples, &layout.target)?;
        voices.push(source);
        targets.push(target);
    }
    let talkers: Vec<String> = voices.iter().flat_map(|s| s.groups.clone()).collect();

    let mut taken = talkers.clone();
    let mut rivals = Vec::new();
    let mut noise = Vec::new();
    for (index, place) in &layout.noise {
        let like = &template.noise[*index];
        let avoid = if like.kind == RIVAL { &taken } else { &talkers };
        let (mut placed, source) = pick(&like.kind, avoid, samples, place)?;
        placed.level_db = like.level_db;
        if like.kind == RIVAL {
            taken.extend(source.groups.iter().cloned());
            rivals.push(source);
        }
        noise.push(placed);
    }

    let target_level_db_spl = uniform(&mut rng, template.target.level_db_spl);
    let drawn_snr_db = uniform(&mut rng, template.mix.snr_db);
    let (snr_db, rival_snr_db) = if rivals.is_empty() {
        (drawn_snr_db, None)
    } else {
        // Every noise source as power, where a rival is 1.
        let level = |placed: &Placed| placed.level_db.unwrap_or(0.0);
        let rival_db = noise.iter().find(|n| n.kind == RIVAL).map_or(0.0, level);
        let power = |n: &Placed| libm::pow(10.0, (level(n) - rival_db) / 10.0);
        let total: f64 = noise.iter().map(power).sum();
        (
            round(drawn_snr_db - 10.0 * libm::log10(total)),
            Some(drawn_snr_db),
        )
    };
    let mut targets = targets.into_iter();

    let manifest = Manifest {
        schema: 2,
        renderer_version: RENDERER_VERSION,
        split: inputs.split,
        template: template.name.clone(),
        index,
        stratum: template.target.stratum,
        seed,
        sample_rate: template.sample_rate,
        samples,
        head_sha256: inputs.head_sha256.to_owned(),
        mics_sha256: inputs.mics_sha256.to_owned(),
        deaf_side: inputs.deaf_side.unwrap_or(template.listener.deaf_side),
        listener_m: layout.listener_m,
        room_m: layout.room_m,
        rt60_s: layout.rt60_s,
        target: targets.next().expect("there is always a target"),
        more_targets: targets.collect(),
        target_level_db_spl,
        noise,
        snr_db,
        rival_snr_db,
        pitch_gap: pitch_gap(&voices, &rivals)?,
    };
    Ok((manifest, draws))
}

/// Semitones between the most similar target and rival voices, if there are rivals.
fn pitch_gap(targets: &[&Source], rivals: &[&Source]) -> Result<Option<f64>> {
    let mut smallest: Option<f64> = None;
    for target in targets.iter().filter(|_| !rivals.is_empty()) {
        for rival in rivals {
            let pitch = |s: &Source| {
                s.pitch_hz
                    .with_context(|| format!("{}: no pitch_hz", s.path))
            };
            let gap = (12.0 * libm::log2(pitch(target)? / pitch(rival)?)).abs();
            smallest = Some(smallest.map_or(gap, |s| s.min(gap)));
        }
    }
    Ok(smallest.map(round))
}

/// Splits `total` scenes across templates as evenly as possible.
pub fn share(total: usize, templates: usize, position: usize) -> usize {
    total / templates + usize::from(position < total % templates)
}

struct Layout {
    room_m: Point,
    rt60_s: f64,
    listener_m: Point,
    target: Place,
    partner: Option<Place>,
    /// When each turn is, as `[first, end]` in samples. Empty without a partner.
    turns: Vec<[u64; 2]>,
    /// Each with the index of its `[[noise]]`.
    noise: Vec<(usize, Place)>,
}

struct Place {
    azimuth_deg: f64,
    distance_m: f64,
    position_m: Point,
}

impl Place {
    fn with(&self, kind: &str, source: &Source, start_sample: u64) -> Placed {
        Placed {
            kind: kind.to_owned(),
            path: source.path.clone(),
            sha256: source.sha256.clone(),
            start_sample,
            azimuth_deg: self.azimuth_deg,
            distance_m: self.distance_m,
            position_m: self.position_m,
            span: None,
            level_db: None,
        }
    }
}

impl Layout {
    /// `None` if this draw is impossible: something is outside the room, or the
    /// room cannot have the drawn reverberation time.
    fn draw(template: &Template, deaf_side: Option<Side>, rng: &mut ChaCha8Rng) -> Option<Self> {
        let mirror = deaf_side.is_some_and(|side| side != template.listener.deaf_side);

        let size = &template.room.size_m;
        let room_m: Point = std::array::from_fn(|i| uniform(rng, [size.min[i], size.max[i]]));
        let rt60_s = uniform(rng, template.room.rt60_s);

        let mut listener_m = template.listener.position_m;
        if mirror {
            listener_m[1] = round(room_m[1] - listener_m[1]);
        }

        let place = |rng: &mut ChaCha8Rng, azimuth: Range, distance: Range| {
            let azimuth = uniform(rng, azimuth);
            let azimuth = if mirror { -azimuth } else { azimuth };
            let azimuth_deg = match azimuth {
                a if a > 180.0 => round(a - 360.0),
                a if a < -180.0 => round(a + 360.0),
                a => a,
            };
            let distance_m = uniform(rng, distance);
            // `libm` gives the same digits on every platform; `f64::sin` may not.
            let radians = azimuth_deg.to_radians();
            Place {
                azimuth_deg,
                distance_m,
                position_m: [
                    round(listener_m[0] + distance_m * libm::cos(radians)),
                    round(listener_m[1] + distance_m * libm::sin(radians)),
                    listener_m[2],
                ],
            }
        };
        let mut target = place(rng, template.target.azimuth_deg, template.target.distance_m);
        let mut partner = None;
        let mut turns = Vec::new();
        if let Some(p) = &template.target.partner {
            let mut other = place(rng, p.azimuth_deg, p.distance_m);
            if below(rng, 2) == 1 {
                std::mem::swap(&mut target, &mut other);
            }
            partner = Some(other);
            turns = draw_turns(template, p.turns, rng);
        }
        let mut noise = Vec::new();
        for (index, n) in template.noise.iter().enumerate() {
            let count = match n.count {
                Some([fewest, most]) => fewest + below(rng, (most - fewest + 1) as u64) as usize,
                None => 1,
            };
            let [low, high] = n.azimuth_deg;
            let width = (high - low) / count as f64;
            for i in 0..count {
                let part = match count {
                    1 => n.azimuth_deg,
                    _ => [low + width * i as f64, low + width * (i + 1) as f64],
                };
                noise.push((index, place(rng, part, n.distance_m)));
            }
        }

        let inside =
            |p: &Point| (0..3).all(|i| p[i] >= WALL_MARGIN_M && p[i] <= room_m[i] - WALL_MARGIN_M);
        let fits = inside(&listener_m)
            && inside(&target.position_m)
            && partner.iter().all(|p| inside(&p.position_m))
            && noise.iter().all(|(_, n)| inside(&n.position_m))
            && sabine_absorption(room_m, rt60_s) <= 1.0;
        fits.then_some(Self {
            room_m,
            rt60_s,
            listener_m,
            target,
            partner,
            turns,
            noise,
        })
    }
}

/// Fills the scene with turns of different lengths, with a short pause between them.
fn draw_turns(template: &Template, count: usize, rng: &mut ChaCha8Rng) -> Vec<[u64; 2]> {
    let shares: Vec<f64> = (0..count)
        .map(|_| uniform(rng, [1.0, TURN_SPREAD]))
        .collect();
    let speech_s = template.duration_s - TURN_GAP_S * (count - 1) as f64;
    let seconds_per_share = speech_s / shares.iter().sum::<f64>();
    let sample = |s: f64| (s * f64::from(template.sample_rate)).round() as u64;
    let mut start = 0.0;
    shares
        .iter()
        .map(|share| {
            let end = start + share * seconds_per_share;
            let turn = [sample(start), sample(end)];
            start = end + TURN_GAP_S;
            turn
        })
        .collect()
}

/// Wall absorption needed for a reverberation time. Above 1 is impossible, and
/// Pyroomacoustics refuses to render it.
fn sabine_absorption([x, y, z]: Point, rt60_s: f64) -> f64 {
    let volume = x * y * z;
    let surface = 2.0 * (x * y + y * z + x * z);
    0.1611 * volume / (surface * rt60_s)
}

fn scene_rng(template: &Template, index: usize, split: Split) -> ChaCha8Rng {
    let key = serde_json::to_vec(&(
        "crosim-scene-1",
        split,
        &template.name,
        template.seed,
        index,
    ))
    .expect("a scene key is always valid JSON");
    ChaCha8Rng::from_seed(Sha256::digest(key).into())
}

/// Uniform in the range, rounded to 0.001 so manifests stay readable.
fn uniform(rng: &mut ChaCha8Rng, [min, max]: Range) -> f64 {
    let unit = (rng.next_u64() >> 11) as f64 / (1u64 << 53) as f64;
    round(min + (max - min) * unit)
}

/// Uniform integer in `0..n`.
fn below(rng: &mut ChaCha8Rng, n: u64) -> u64 {
    ((u128::from(rng.next_u64()) * u128::from(n)) >> 64) as u64
}

fn round(x: f64) -> f64 {
    (x * 1000.0).round() / 1000.0
}
