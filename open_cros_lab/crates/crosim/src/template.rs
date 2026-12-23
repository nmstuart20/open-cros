//! Scene templates (SPEC §4.1): the hand-written TOML that `crosim gen` expands.

use std::{fs, path::Path};

use anyhow::{Context, Result, ensure};
use clap::ValueEnum;
use serde::{Deserialize, Serialize};

/// `[min, max]`
pub type Range = [f64; 2];
/// `[x, y, z]` in metres. The listener faces +x and +y is to their left.
pub type Point = [f64; 3];

/// Reserved for the scored talker (SPEC §4.3).
pub const SPEECH: &str = "speech";

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize, ValueEnum)]
#[serde(rename_all = "snake_case")]
pub enum Side {
    Left,
    Right,
}

/// SPEC §4.2
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Stratum {
    GoodNoiseDeaf,
    DeafNoiseGood,
    FrontNoiseDeaf,
    FrontNoiseGood,
    FrontDiffuse,
    DeafQuiet,
    FrontQuiet,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Template {
    pub schema: u32,
    pub name: String,
    pub seed: u64,
    pub count: usize,
    pub duration_s: f64,
    pub sample_rate: u32,
    pub listener: Listener,
    pub room: Room,
    pub target: Target,
    pub noise: Vec<Noise>,
    pub mix: Mix,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Listener {
    pub deaf_side: Side,
    pub position_m: Point,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Room {
    pub size_m: SizeRange,
    pub rt60_s: Range,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SizeRange {
    pub min: Point,
    pub max: Point,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Target {
    pub stratum: Stratum,
    pub azimuth_deg: Range,
    pub distance_m: Range,
    pub level_db_spl: Range,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Noise {
    pub kind: String,
    pub azimuth_deg: Range,
    pub distance_m: Range,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Mix {
    pub snr_db: Range,
}

impl Template {
    pub fn load(path: &Path) -> Result<Self> {
        let text = fs::read_to_string(path);
        text.map_err(anyhow::Error::from)
            .and_then(|t| Self::parse(&t))
            .with_context(|| format!("template {}", path.display()))
    }

    pub fn parse(text: &str) -> Result<Self> {
        let template: Self = toml::from_str(text)?;
        template.validate()?;
        Ok(template)
    }

    fn validate(&self) -> Result<()> {
        ensure!(self.schema == 1, "schema must be 1");
        ensure!(!self.name.is_empty(), "name is empty");
        ensure!(
            self.sample_rate as usize == cros_abi::FS,
            "sample_rate must be {}",
            cros_abi::FS
        );
        ensure!(
            self.duration_s > 0.0 && self.duration_s <= 60.0,
            "duration_s must be above 0 and at most 60"
        );

        for axis in 0..3 {
            let size = [self.room.size_m.min[axis], self.room.size_m.max[axis]];
            check_range("room.size_m", size, 1.0, 100.0)?;
        }
        check_range("room.rt60_s", self.room.rt60_s, 0.05, 10.0)?;
        check_range("target.level_db_spl", self.target.level_db_spl, 0.0, 120.0)?;
        check_range("mix.snr_db", self.mix.snr_db, -60.0, 60.0)?;

        ensure!(!self.noise.is_empty(), "at least one [[noise]] is needed");
        for noise in &self.noise {
            ensure!(
                noise.kind != SPEECH,
                "noise cannot be `{SPEECH}`: the target would be ambiguous"
            );
        }
        let places = std::iter::once((self.target.azimuth_deg, self.target.distance_m))
            .chain(self.noise.iter().map(|n| (n.azimuth_deg, n.distance_m)));
        for (azimuth, distance) in places {
            check_range("azimuth_deg", azimuth, -180.0, 180.0)?;
            check_range("distance_m", distance, 0.2, 100.0)?;
        }

        self.check_stratum()
    }

    /// Results are reported per stratum, so a wrong label would hide harm.
    fn check_stratum(&self) -> Result<()> {
        use Stratum::*;

        // Azimuth measured toward the deaf side, whichever side that is.
        let toward_deaf = |[low, high]: Range| match self.listener.deaf_side {
            Side::Left => [low, high],
            Side::Right => [-high, -low],
        };
        let within = |azimuth: Range, low: f64, high: f64| {
            let [a, b] = toward_deaf(azimuth);
            a >= low && b <= high
        };
        let front = |azimuth| within(azimuth, -30.0, 30.0);
        let deaf = |azimuth| within(azimuth, 45.0, 135.0);
        let good = |azimuth| within(azimuth, -135.0, -45.0);

        let target = self.target.azimuth_deg;
        let all_noise =
            |test: &dyn Fn(Range) -> bool| self.noise.iter().all(|n| test(n.azimuth_deg));
        let quiet = self.mix.snr_db[0] >= 20.0;

        let (ok, needs) = match self.target.stratum {
            GoodNoiseDeaf => (
                good(target) && all_noise(&deaf),
                "target on the good side, noise on the deaf side",
            ),
            DeafNoiseGood => (
                deaf(target) && all_noise(&good),
                "target on the deaf side, noise on the good side",
            ),
            FrontNoiseDeaf => (
                front(target) && all_noise(&deaf),
                "target in front, noise on the deaf side",
            ),
            FrontNoiseGood => (
                front(target) && all_noise(&good),
                "target in front, noise on the good side",
            ),
            FrontDiffuse => (
                front(target) && self.noise.len() >= 4,
                "target in front, at least 4 noise sources",
            ),
            DeafQuiet => (
                deaf(target) && quiet,
                "target on the deaf side, SNR of at least 20 dB",
            ),
            FrontQuiet => (
                front(target) && quiet,
                "target in front, SNR of at least 20 dB",
            ),
        };
        ensure!(
            ok,
            "stratum {:?} needs: {needs} (front is within 30 degrees, a side is 45 to 135)",
            self.target.stratum
        );
        Ok(())
    }
}

fn check_range(name: &str, [min, max]: Range, lowest: f64, highest: f64) -> Result<()> {
    // Written so that NaN fails.
    ensure!(
        min >= lowest && min <= max && max <= highest,
        "{name} [{min}, {max}] must be ordered and within [{lowest}, {highest}]"
    );
    Ok(())
}
