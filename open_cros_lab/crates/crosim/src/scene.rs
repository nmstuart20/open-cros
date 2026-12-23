//! Expands templates into fully resolved scenes.
//!
//! A manifest is one line of JSON and names everything the renderer needs,
//! including the hash of each input file. The scene hash is the SHA-256 of that
//! line, so changing any input changes the hash.

use anyhow::{Result, bail, ensure};
use rand_chacha::{
    ChaCha8Rng,
    rand_core::{Rng, SeedableRng},
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::{
    catalog::{Source, Split, sha256_hex},
    template::{Point, Range, SPEECH, Side, Stratum, Template},
};

/// Raise this whenever the renderer would produce different audio from the same
/// manifest. The renderer must refuse any other version.
pub const RENDERER_VERSION: u32 = 2;

/// Closest that a source or the listener may be to a wall, floor or ceiling.
const WALL_MARGIN_M: f64 = 0.2;

const MAX_DRAWS: usize = 10_000;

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
    pub target_level_db_spl: f64,
    pub noise: Vec<Placed>,
    pub snr_db: f64,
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
    let mut pick = |kind: &str, avoid: &[String], place: &Place| -> Result<(Placed, Vec<String>)> {
        let choices: Vec<&Source> = inputs
            .sources
            .iter()
            .filter(|s| s.split == inputs.split && s.kind == kind && s.samples >= samples)
            .filter(|s| !s.groups.iter().any(|g| avoid.contains(g)))
            .collect();
        ensure!(
            !choices.is_empty(),
            "template {}: no `{kind}` source in split {:?} is at least {} s long",
            template.name,
            inputs.split,
            template.duration_s
        );
        let source = choices[below(&mut rng, choices.len() as u64) as usize];
        let placed = Placed {
            kind: kind.to_owned(),
            path: source.path.clone(),
            sha256: source.sha256.clone(),
            start_sample: below(&mut rng, source.samples - samples + 1),
            azimuth_deg: place.azimuth_deg,
            distance_m: place.distance_m,
            position_m: place.position_m,
        };
        Ok((placed, source.groups.clone()))
    };

    // The target talker must not also be heard in the noise.
    let (target, talkers) = pick(SPEECH, &[], &layout.target)?;
    let noise = template
        .noise
        .iter()
        .zip(&layout.noise)
        .map(|(noise, place)| Ok(pick(&noise.kind, &talkers, place)?.0))
        .collect::<Result<_>>()?;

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
        target,
        target_level_db_spl: uniform(&mut rng, template.target.level_db_spl),
        noise,
        snr_db: uniform(&mut rng, template.mix.snr_db),
    };
    Ok((manifest, draws))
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
    noise: Vec<Place>,
}

struct Place {
    azimuth_deg: f64,
    distance_m: f64,
    position_m: Point,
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

        let mut place = |azimuth: Range, distance: Range| {
            let azimuth = uniform(rng, azimuth);
            let azimuth_deg = if mirror { -azimuth } else { azimuth };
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
        let target = place(template.target.azimuth_deg, template.target.distance_m);
        let noise: Vec<Place> = template
            .noise
            .iter()
            .map(|n| place(n.azimuth_deg, n.distance_m))
            .collect();

        let inside =
            |p: &Point| (0..3).all(|i| p[i] >= WALL_MARGIN_M && p[i] <= room_m[i] - WALL_MARGIN_M);
        let fits = inside(&listener_m)
            && inside(&target.position_m)
            && noise.iter().all(|n| inside(&n.position_m))
            && sabine_absorption(room_m, rt60_s) <= 1.0;
        fits.then_some(Self {
            room_m,
            rt60_s,
            listener_m,
            target,
            noise,
        })
    }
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
