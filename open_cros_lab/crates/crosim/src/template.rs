//! Scene templates (SPEC §4.1): the hand-written TOML that `crosim gen` expands.

use std::{fs, path::Path};

use anyhow::{Context, Result, ensure};
use clap::ValueEnum;
use serde::{Deserialize, Serialize};

/// `[min, max]`
pub type Range = [f64; 2];
/// `[x, y, z]` in metres. The listener faces +x and +y is to their left.
pub type Point = [f64; 3];

/// Reserved for the scored talkers (SPEC §4.3).
pub const SPEECH: &str = "speech";
/// One talker who competes with the target (SPEC §4.6). Allowed only in the cocktail-party
/// strata, whose rule for telling the two apart is that nobody rival is near the front.
pub const RIVAL: &str = "rival";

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
    CocktailDeaf,
    CocktailGood,
    CocktailAround,
    CocktailTurns,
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
    /// A second talker who takes turns with the first.
    pub partner: Option<Partner>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Partner {
    pub azimuth_deg: Range,
    pub distance_m: Range,
    /// Turns in the scene, both talkers together. Either may start.
    pub turns: usize,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Noise {
    pub kind: String,
    /// May run past 180, so that a range can go around behind the listener.
    pub azimuth_deg: Range,
    pub distance_m: Range,
    /// `[fewest, most]` sources like this. The azimuth range is split evenly between
    /// them, so that no two are in the same place.
    pub count: Option<[usize; 2]>,
    /// Level compared with the other noise sources. 0 if missing.
    pub level_db: Option<f64>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Mix {
    /// Target against all noise together or, with rivals, against each rival.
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
            let [fewest, most] = noise.count.unwrap_or([1, 1]);
            ensure!(
                1 <= fewest && fewest <= most && most <= 16,
                "noise.count must be ordered and within [1, 16]"
            );
            let level = noise.level_db.unwrap_or(0.0);
            check_range("noise.level_db", [level, level], -60.0, 60.0)?;
        }
        if let Some(partner) = &self.target.partner {
            ensure!(
                (2..=9).contains(&partner.turns),
                "partner.turns must be 2 to 9"
            );
        }
        let places = std::iter::once((self.target.azimuth_deg, self.target.distance_m))
            .chain((self.target.partner.iter()).map(|p| (p.azimuth_deg, p.distance_m)))
            .chain(self.noise.iter().map(|n| (n.azimuth_deg, n.distance_m)));
        for (azimuth, distance) in places {
            check_range("azimuth_deg", azimuth, -360.0, 360.0)?;
            ensure!(
                azimuth[1] - azimuth[0] <= 360.0,
                "azimuth_deg covers more than a full circle"
            );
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

        // The rule for who the target is (SPEC §4.6): people talking to the listener are
        // within 30 degrees of the front, and rivals at least 60 degrees from it.
        let rivals: Vec<&Noise> = self.noise.iter().filter(|n| n.kind == RIVAL).collect();
        let most_rivals: usize = rivals.iter().map(|n| n.count.unwrap_or([1, 1])[1]).sum();
        let away = |azimuth| within(azimuth, 60.0, 300.0) || within(azimuth, -300.0, -60.0);
        let only_rivals = rivals.len() == self.noise.len();
        let clear = !rivals.is_empty() && rivals.iter().all(|n| away(n.azimuth_deg));
        let partner = self.target.partner.as_ref();
        let cocktail = matches!(
            self.target.stratum,
            CocktailDeaf | CocktailGood | CocktailAround | CocktailTurns
        );
        ensure!(
            cocktail || rivals.is_empty(),
            "`{RIVAL}` is only for the cocktail-party strata: the target would be ambiguous"
        );
        ensure!(
            partner.is_none() || self.target.stratum == CocktailTurns,
            "target.partner is only for CocktailTurns"
        );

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
            CocktailDeaf => (
                front(target) && clear && only_rivals && most_rivals == 1 && all_noise(&deaf),
                "target in front, one rival on the deaf side, at least 60 degrees from the front",
            ),
            CocktailGood => (
                front(target) && clear && only_rivals && most_rivals == 1 && all_noise(&good),
                "target in front, one rival on the good side, at least 60 degrees from the front",
            ),
            CocktailAround => (
                front(target) && clear && most_rivals >= 2,
                "target in front, several rivals, all at least 60 degrees from the front",
            ),
            CocktailTurns => (
                front(target) && clear && partner.is_some_and(|p| front(p.azimuth_deg)),
                "target and target.partner in front, rivals at least 60 degrees from the front",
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
