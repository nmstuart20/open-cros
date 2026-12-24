//! The checks a candidate must pass before it is scored (SPEC §6.2, §6.3).

use std::{f64::consts::PI, time::Duration};

use cros_abi::{BLOCK, FS, MAX_DELAY, MAX_TABLE_BYTES};
use rand_chacha::{ChaCha8Rng, rand_core::SeedableRng};
use serde::Serialize;

use crate::{
    Failure,
    build::{Built, Sizes, build},
    device::{FULL_SCALE_PA, gaussian},
    host::{TIMEOUT, play},
    lint::lint,
    program::Program,
    sandbox::Sandbox,
};

const BUILD_TIMEOUT: Duration = Duration::from_secs(60);

/// Probe noise at the good and deaf side, in dB SPL. An algorithm that turns itself
/// down on some of these should still play on others.
const PROBES: [(f64, f64); 3] = [(65.0, 65.0), (50.0, 70.0), (70.0, 50.0)];
const PROBE_SAMPLES: usize = FS / 2;

/// Noise that comes and goes like syllables, at the good side, the deaf side or both.
/// An algorithm could keep its delay for sound like that.
const BURSTS: [(bool, bool); 3] = [(false, true), (true, false), (true, true)];
const BURST_SAMPLES: usize = FS;
const SYLLABLES_HZ: f64 = 4.0;
const BURST_DB: f64 = 70.0;
const BACKGROUND_DB: f64 = 40.0;

/// Output counts if it has at least this share of the louder input's energy: -60 dB.
const AUDIBLE: f64 = 1e-6;

/// Longest delay that is measured rather than reported as unrelated output: 100 ms.
const MAX_LAG: usize = FS / 10;

/// Unrelated noise this long correlates at about 0.05 at most.
const MIN_CORRELATION: f64 = 0.1;

/// Delay during bursts is looked for in windows this long: 64 ms.
const WINDOW: usize = 1024;
/// A window counts as late if it follows older input this well, and better than allowed
/// input by `LATE_MARGIN`. Unrelated noise reaches about 0.13.
const LATE_CORRELATION: f64 = 0.25;
const LATE_MARGIN: f64 = 0.15;

/// Noise added to a scene to find the delay there, relative to each microphone. Too faint
/// to change what an algorithm decides.
const MARK_DB: f64 = -40.0;
/// The chance that unrelated output passes for a measured delay is about e to the minus
/// this, times 3,000 lags.
const CERTAINTY: f64 = 25.0;

/// Blocks played to count instructions, after as many to start up.
const COUNTED_BLOCKS: usize = 100;

/// Where a candidate is compiled and run.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Place {
    /// On this computer, with nothing to contain it.
    Here,
    Sandbox,
}

/// A built candidate.
pub enum Candidate {
    Here(Built),
    Sandboxed(Sandbox),
}

impl Candidate {
    fn build(program: &Program, place: Place) -> Result<Self, Failure> {
        Ok(match place {
            Place::Here => Self::Here(build(program, BUILD_TIMEOUT)?),
            Place::Sandbox => Self::Sandboxed(Sandbox::start(program, BUILD_TIMEOUT)?),
        })
    }

    fn sizes(&self) -> Sizes {
        match self {
            Self::Here(built) => built.sizes,
            Self::Sandboxed(sandbox) => sandbox.sizes,
        }
    }

    /// What the candidate wants to add to the good ear, as long as the input.
    pub fn play(&self, good: &[f32], deaf: &[f32]) -> Result<Vec<f32>, Failure> {
        match self {
            Self::Here(built) => play(&built.host, good, deaf, TIMEOUT),
            Self::Sandboxed(sandbox) => sandbox.play(good, deaf),
        }
    }
}

pub struct Passed {
    pub candidate: Candidate,
    pub facts: Facts,
}

/// What the gate measured (SPEC §7.4).
#[derive(Debug, Serialize)]
pub struct Facts {
    /// Samples the algorithm adds, or `None` if it stayed silent on every probe. Then
    /// `run` measures it in the scenes, and `None` is left only for silence there too.
    pub delay: Option<usize>,
    pub sizes: Sizes,
    /// Executed per block by the processor of this computer, not the Teensy's. Only the
    /// sandbox can count them.
    pub instructions_per_block: Option<u64>,
}

pub fn check(program: &Program, place: Place) -> Result<Passed, Failure> {
    let violations = lint(&program.source);
    if !violations.is_empty() {
        let lines: Vec<String> = violations.iter().map(ToString::to_string).collect();
        return Err(Failure::rejected("lint", lines.join("\n")));
    }

    let limit_tables = |what: &str, bytes: u64| {
        if bytes <= MAX_TABLE_BYTES as u64 {
            return Ok(());
        }
        let detail = format!("{what} take {bytes} bytes; the limit is {MAX_TABLE_BYTES}");
        Err(Failure::rejected("tables", detail))
    };
    // Checked before the build too, which would leave out weights that nothing uses.
    limit_tables("the weights", program.weights.len() as u64)?;
    let candidate = Candidate::build(program, place)?;
    let sizes = candidate.sizes();
    limit_tables("constant tables", sizes.tables)?;

    let delay = measure_delay(&candidate)?.max(delay_in_bursts(&candidate)?);
    delay.map(within_limit).transpose()?;
    let instructions_per_block = match &candidate {
        Candidate::Here(_) => None,
        Candidate::Sandboxed(sandbox) => Some(count_instructions(sandbox)?),
    };
    Ok(Passed {
        candidate,
        facts: Facts {
            delay,
            sizes,
            instructions_per_block,
        },
    })
}

fn within_limit(delay: usize) -> Result<usize, Failure> {
    if delay <= MAX_DELAY {
        return Ok(delay);
    }
    let detail = format!("adds {delay} samples of delay; the limit is {MAX_DELAY}");
    Err(Failure::rejected("delay", detail))
}

fn does_not_follow() -> Failure {
    let detail = "the output does not follow either input within 100 ms";
    Failure::rejected("delay", detail)
}

/// Whether nothing worth measuring was played: 60 dB below the louder input.
fn is_silent(output: &[f32], inputs: [&[f32]; 2]) -> bool {
    energy(output) < AUDIBLE * inputs.map(energy).into_iter().fold(0.0, f64::max)
}

/// Gaussian noise whose level in dB SPL is a function of time in seconds.
fn noise(rng: &mut ChaCha8Rng, samples: usize, db_spl: impl Fn(f64) -> f64) -> Vec<f32> {
    (0..samples)
        .map(|n| {
            let level = db_spl(n as f64 / FS as f64);
            let gain = 20e-6 * libm::pow(10.0, level / 20.0) / f64::from(FULL_SCALE_PA);
            (gain * gaussian(rng)) as f32
        })
        .collect()
}

/// The longest delay over all steady probes.
fn measure_delay(candidate: &Candidate) -> Result<Option<usize>, Failure> {
    let mut longest = None;
    for (seed, (good_db, deaf_db)) in PROBES.into_iter().enumerate() {
        let mut rng = ChaCha8Rng::seed_from_u64(seed as u64);
        // Independent, unlike real microphones, so that sound from one side can't be
        // mistaken for delayed sound from the other.
        let good = noise(&mut rng, PROBE_SAMPLES, |_| good_db);
        let deaf = noise(&mut rng, PROBE_SAMPLES, |_| deaf_db);
        let output = candidate.play(&good, &deaf)?;

        if is_silent(&output, [&good, &deaf]) {
            continue;
        }
        let (correlation, lag) = [&good, &deaf]
            .into_iter()
            .map(|input| best_lag(&output, input))
            .max_by(|a, b| a.0.total_cmp(&b.0))
            .expect("there are two inputs");
        if correlation < MIN_CORRELATION {
            return Err(does_not_follow());
        }
        longest = longest.max(Some(lag));
    }
    Ok(longest)
}

/// The longest delay over the limit that shows up at any moment of a bursting probe.
fn delay_in_bursts(candidate: &Candidate) -> Result<Option<usize>, Failure> {
    let mut longest = None;
    for (seed, bursting) in BURSTS.into_iter().enumerate() {
        let mut rng = ChaCha8Rng::seed_from_u64(100 + seed as u64);
        let mut side = |bursts: bool| {
            noise(&mut rng, BURST_SAMPLES, |t| {
                let open = libm::sin(2.0 * PI * SYLLABLES_HZ * t).max(0.0);
                match bursts {
                    true => BACKGROUND_DB + open * (BURST_DB - BACKGROUND_DB),
                    false => BACKGROUND_DB,
                }
            })
        };
        let (good, deaf) = (side(bursting.0), side(bursting.1));
        let output = candidate.play(&good, &deaf)?;
        for start in (MAX_LAG..BURST_SAMPLES - WINDOW).step_by(WINDOW / 2) {
            let found = correlations(&output, [&good, &deaf], start);
            longest = longest.max(found.as_ref().and_then(late_lag));
        }
    }
    Ok(longest)
}

/// What the delay looked like in one scene, or in several.
#[derive(Default)]
pub struct SceneDelays {
    /// Moments at which the candidate played.
    windows: usize,
    /// For each side and lag, the sum over those moments of the squared correlation. It is
    /// squared because an algorithm may play one band upside down and another not.
    follows: [Vec<f64>; 2],
    /// The longest delay over the limit that was clear at any moment.
    late: Option<usize>,
}

impl SceneDelays {
    /// For a candidate that was silent on every probe, so that its delay is only known
    /// from where it plays. `output` is what it played for this input.
    ///
    /// Scenes can't be compared with the output directly: speech resembles itself a few
    /// milliseconds later, and both microphones hear the same talkers. So the scene is
    /// played again with faint noise on each microphone, which resembles nothing else. What
    /// changes in the output is that noise, as late as the candidate plays it.
    pub fn measure(
        candidate: &Candidate,
        inputs: [&[f32]; 2],
        output: &[f32],
        seed: u64,
    ) -> Result<Self, Failure> {
        let starts: Vec<usize> = (MAX_LAG..output.len().saturating_sub(WINDOW))
            .step_by(WINDOW / 2)
            .filter(|&start| {
                let window = |x: &[f32]| energy(&x[start..start + WINDOW]);
                window(output) >= AUDIBLE * inputs.map(window).into_iter().fold(0.0, f64::max)
            })
            .collect();
        if starts.is_empty() {
            return Ok(Self::default());
        }

        let mut rng = ChaCha8Rng::seed_from_u64(seed);
        let [(good, good_mark), (deaf, deaf_mark)] = inputs.map(|input| {
            let rms = (energy(input) / input.len() as f64).sqrt();
            let level = rms * libm::pow(10.0, MARK_DB / 20.0);
            let mark = |&x: &f32| {
                let marked = (x + (level * gaussian(&mut rng)) as f32).clamp(-1.0, 1.0);
                (marked, marked - x)
            };
            input.iter().map(mark).unzip::<_, _, Vec<_>, Vec<_>>()
        });
        let marked = candidate.play(&good, &deaf)?;
        let change: Vec<f32> = marked.iter().zip(output).map(|(a, b)| a - b).collect();

        let mut delays = Self::default();
        for start in starts {
            delays.windows += 1;
            if let Some(found) = correlations(&change, [&good_mark, &deaf_mark], start) {
                delays.late = delays.late.max(late_lag(&found));
                let squares = found.map(|side| side.into_iter().map(|c| c * c).collect());
                delays.add_follows(squares);
            }
        }
        Ok(delays)
    }

    pub fn add(&mut self, other: Self) {
        self.windows += other.windows;
        self.late = self.late.max(other.late);
        self.add_follows(other.follows);
    }

    fn add_follows(&mut self, other: [Vec<f64>; 2]) {
        for (sums, squares) in self.follows.iter_mut().zip(other) {
            sums.resize(sums.len().max(squares.len()), 0.0);
            for (sum, square) in sums.iter_mut().zip(squares) {
                *sum += square;
            }
        }
    }

    /// The delay, or `None` if the candidate stayed silent. Rejects one that is late, at
    /// any moment or on the whole.
    pub fn delay(&self) -> Result<Option<usize>, Failure> {
        if self.windows == 0 {
            return Ok(None);
        }
        if let Some(late) = self.late {
            return within_limit(late).map(Some);
        }
        let (strongest, lag) = self
            .follows
            .iter()
            .flat_map(|sums| sums.iter().zip(0..))
            .max_by(|a, b| a.0.total_cmp(b.0))
            .ok_or_else(does_not_follow)?;
        // With unrelated noise each square is 1 / WINDOW on average, and the sum over n
        // windows stays below this (a bound on the chi-squared distribution).
        let n = self.windows as f64;
        let chance = (n + 2.0 * (CERTAINTY * n).sqrt() + 2.0 * CERTAINTY) / WINDOW as f64;
        if *strongest < chance {
            return Err(does_not_follow());
        }
        within_limit(lag).map(Some)
    }
}

/// How well one window of the output follows each input, for every lag up to `MAX_LAG`.
/// `None` if the output is zero.
fn correlations(output: &[f32], inputs: [&[f32]; 2], start: usize) -> Option<[Vec<f64>; 2]> {
    let output = &output[start..start + WINDOW];
    let output_energy = energy(output);
    if output_energy == 0.0 {
        return None;
    }
    Some(inputs.map(|input| {
        let slice = |lag: usize| &input[start - lag..start - lag + WINDOW];
        // One scale for all lags. With each lag's own, a slice that holds only the edge
        // of a burst would be a few loud samples, which fit anything.
        let loudest = (0..=MAX_LAG)
            .step_by(WINDOW / 8)
            .map(|lag| energy(slice(lag)))
            .fold(0.0, f64::max);
        let scale = (output_energy * loudest).sqrt();
        (0..=MAX_LAG)
            .map(|lag| dot(output, slice(lag)).abs() / scale)
            .collect()
    }))
}

/// The delay in one window, if the output there clearly follows input that is too old.
fn late_lag(correlations: &[Vec<f64>; 2]) -> Option<usize> {
    let strongest = |lags: std::ops::RangeInclusive<usize>| {
        correlations
            .iter()
            .flat_map(|side| lags.clone().map(|lag| (side[lag], lag)))
            .max_by(|a, b| a.0.total_cmp(&b.0))
            .expect("there is at least one lag")
    };
    let (allowed, _) = strongest(0..=MAX_DELAY);
    let (late, lag) = strongest(MAX_DELAY + 1..=MAX_LAG);
    (late > LATE_CORRELATION && late > allowed + LATE_MARGIN).then_some(lag)
}

/// Compares two lengths of the same probe, so that starting up is not counted.
fn count_instructions(sandbox: &Sandbox) -> Result<u64, Failure> {
    let mut rng = ChaCha8Rng::seed_from_u64(200);
    let samples = 2 * COUNTED_BLOCKS * BLOCK;
    let (level_good, level_deaf) = PROBES[0];
    let good = noise(&mut rng, samples, |_| level_good);
    let deaf = noise(&mut rng, samples, |_| level_deaf);
    let half = samples / 2;
    let short = sandbox.instructions(&good[..half], &deaf[..half])?;
    let long = sandbox.instructions(&good, &deaf)?;
    Ok(long.saturating_sub(short) / COUNTED_BLOCKS as u64)
}

/// Strongest normalized correlation, and the delay at which it occurs.
fn best_lag(output: &[f32], input: &[f32]) -> (f64, usize) {
    let scale = (energy(output) * energy(input)).sqrt();
    (0..=MAX_LAG)
        .map(|lag| (dot(&output[lag..], input).abs() / scale, lag))
        .max_by(|a, b| a.0.total_cmp(&b.0))
        .expect("there is at least one lag")
}

/// Up to the end of the shorter one.
fn dot(a: &[f32], b: &[f32]) -> f64 {
    a.iter()
        .zip(b)
        .map(|(&a, &b)| f64::from(a) * f64::from(b))
        .sum()
}

fn energy(x: &[f32]) -> f64 {
    dot(x, x)
}
