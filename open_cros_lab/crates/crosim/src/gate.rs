//! The checks a candidate must pass before it is scored (SPEC §6.2, §6.3).

use std::{f64::consts::PI, time::Duration};

use cros_abi::{BLOCK, FS, MAX_DELAY, MAX_TABLE_BYTES, MICS};
use rand_chacha::{ChaCha8Rng, rand_core::SeedableRng};
use serde::Serialize;

use crate::{
    Failure,
    build::{Built, Sizes, build},
    device::{FULL_SCALE_PA, Signals, gaussian},
    feedback::{ENOUGH_MARGIN_DB, Feedback, MOST_MARGIN_DB},
    host::{TIMEOUT, play},
    lint::lint,
    program::Program,
    sandbox::Sandbox,
};

const BUILD_TIMEOUT: Duration = Duration::from_secs(60);

/// Probe noise at each microphone, in the order of `Block`, in dB SPL. An algorithm that
/// turns itself down on some of these should still play on others.
const PROBES: [[f64; MICS]; 6] = [
    [65.0, 65.0, 65.0, 65.0, 65.0],
    [50.0, 70.0, 50.0, 50.0, 50.0],
    [70.0, 50.0, 50.0, 50.0, 50.0],
    [50.0, 50.0, 70.0, 50.0, 50.0],
    [50.0, 50.0, 50.0, 70.0, 50.0],
    [50.0, 50.0, 50.0, 50.0, 70.0],
];
const PROBE_SAMPLES: usize = FS / 2;
/// The probes from here on tell a program that uses two microphones nothing new.
const FOR_ALL: usize = 3;
/// Every microphone hears the same level in these two, so they stand for all in the
/// feedback check.
const ALL_STEADY: usize = 0;
const ALL_BURSTING: usize = 2;
/// It also takes the steady one at 45 dB SPL. In a loud room the limiter stops a whistle
/// before it stands out.
const QUIETER: f32 = 0.1;

/// Which microphones hear noise that comes and goes like syllables. An algorithm could
/// keep its delay for sound like that. The last three are as in `PROBES`.
const BURSTS: [[bool; MICS]; 6] = [
    [false, true, false, false, false],
    [true, false, false, false, false],
    [true, true, true, true, true],
    [false, false, true, false, false],
    [false, false, false, true, false],
    [false, false, false, false, true],
];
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
/// this, times 8,000 lags.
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
    pub fn play(&self, mics: &Signals) -> Result<Vec<f32>, Failure> {
        self.answer(mics, None)
    }

    /// The same if the microphones also hear the speaker.
    pub fn play_with(&self, mics: &Signals, feedback: &Feedback) -> Result<Vec<f32>, Failure> {
        self.answer(mics, Some(feedback))
    }

    fn answer(&self, mics: &Signals, feedback: Option<&Feedback>) -> Result<Vec<f32>, Failure> {
        match self {
            Self::Here(built) => play(&built.host, mics, feedback, TIMEOUT),
            Self::Sandboxed(sandbox) => sandbox.play(mics, feedback),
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
    /// The lowest on the probes, and after `run` also in the scenes (see `Feedback`).
    pub feedback_margin_db: f64,
}

pub fn check(program: &Program, place: Place, feedback: &Feedback) -> Result<Passed, Failure> {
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

    let steady: Vec<Signals> = PROBES.into_iter().zip(0..).map(steady_probe).collect();
    let bursts: Vec<Signals> = BURSTS.into_iter().zip(100..).map(burst_probe).collect();
    let delay = measure_delay(&candidate, &steady)?.max(delay_in_bursts(&candidate, &bursts)?);
    delay.map(within_limit).transpose()?;
    let instructions_per_block = match &candidate {
        Candidate::Here(_) => None,
        Candidate::Sandboxed(sandbox) => Some(count_instructions(sandbox)?),
    };
    let mut feedback_margin_db = MOST_MARGIN_DB;
    let quiet = steady[ALL_STEADY].each_ref();
    let quiet = quiet.map(|x| x.iter().map(|x| QUIETER * x).collect());
    for probe in [&steady[ALL_STEADY], &quiet, &bursts[ALL_BURSTING]] {
        let output = candidate.play(probe)?;
        let margin_db = feedback_margin(&candidate, probe, &output, feedback)?;
        feedback_margin_db = feedback_margin_db.min(margin_db);
    }
    Ok(Passed {
        candidate,
        facts: Facts {
            delay,
            sizes,
            instructions_per_block,
            feedback_margin_db,
        },
    })
}

/// How far the candidate is from whistling in this room, in dB, where it plays `output` if
/// nothing comes back. Rejects one that whistles, unless the path is only assumed.
pub fn feedback_margin(
    candidate: &Candidate,
    room: &Signals,
    output: &[f32],
    feedback: &Feedback,
) -> Result<f64, Failure> {
    let margin_db = feedback.margin_db(room, output, |path| {
        match candidate.play_with(room, path) {
            Ok(played) => Ok(Some(played)),
            // It plays within bounds here, but may not when it hears a whistle.
            Err(Failure::Rejected { gate, .. }) if gate == "output" || gate == "run" => Ok(None),
            Err(failure) => Err(failure),
        }
    })?;
    if margin_db >= ENOUGH_MARGIN_DB || !feedback.measured {
        return Ok(margin_db);
    }
    let detail = format!(
        "whistles: the margin to a whistle is {margin_db:+.1} dB, and {ENOUGH_MARGIN_DB} dB is \
         needed; amplify the microphones near the speaker less"
    );
    Err(Failure::rejected("feedback", detail))
}

fn within_limit(delay: usize) -> Result<usize, Failure> {
    if delay <= MAX_DELAY {
        return Ok(delay);
    }
    let detail = format!("adds {delay} samples of delay; the limit is {MAX_DELAY}");
    Err(Failure::rejected("delay", detail))
}

fn does_not_follow() -> Failure {
    let detail = "the output does not follow any input within 100 ms";
    Failure::rejected("delay", detail)
}

/// Whether nothing worth measuring was played: 60 dB below the louder input.
fn is_silent(output: &[f32], inputs: &[Vec<f32>]) -> bool {
    let loudest = inputs.iter().map(|input| energy(input)).fold(0.0, f64::max);
    energy(output) < AUDIBLE * loudest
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

/// Independent noise at each microphone, unlike in a room, so that sound from one can't be
/// mistaken for delayed sound from another.
fn steady_probe((levels, seed): ([f64; MICS], u64)) -> Signals {
    let mut rng = ChaCha8Rng::seed_from_u64(seed);
    levels.map(|db_spl| noise(&mut rng, PROBE_SAMPLES, |_| db_spl))
}

fn burst_probe((bursting, seed): ([bool; MICS], u64)) -> Signals {
    let mut rng = ChaCha8Rng::seed_from_u64(seed);
    bursting.map(|bursts| {
        noise(&mut rng, BURST_SAMPLES, |t| {
            let open = libm::sin(2.0 * PI * SYLLABLES_HZ * t).max(0.0);
            match bursts {
                true => BACKGROUND_DB + open * (BURST_DB - BACKGROUND_DB),
                false => BACKGROUND_DB,
            }
        })
    })
}

/// The microphones that the candidate listens to here: all, or only the first two. The
/// others say nothing about its delay, and noise that it never heard can still resemble
/// its output by chance.
fn heard<'a>(
    candidate: &Candidate,
    mics: &'a Signals,
    output: &[f32],
) -> Result<&'a [Vec<f32>], Failure> {
    let mut without = mics.clone();
    without[2..].iter_mut().flatten().for_each(|x| *x = 0.0);
    Ok(match candidate.play(&without)? == output {
        true => &mics[..2],
        false => mics,
    })
}

/// The longest delay over all steady probes.
fn measure_delay(candidate: &Candidate, probes: &[Signals]) -> Result<Option<usize>, Failure> {
    let mut longest = None;
    for (number, probe) in probes.iter().enumerate() {
        let output = candidate.play(probe)?;
        let inputs = heard(candidate, probe, &output)?;
        if inputs.len() == 2 && number >= FOR_ALL || is_silent(&output, inputs) {
            continue;
        }
        let (correlation, lag) = inputs
            .iter()
            .map(|input| best_lag(&output, input))
            .max_by(|a, b| a.0.total_cmp(&b.0))
            .expect("there are inputs");
        if correlation < MIN_CORRELATION {
            return Err(does_not_follow());
        }
        longest = longest.max(Some(lag));
    }
    Ok(longest)
}

/// The longest delay over the limit that shows up at any moment of a bursting probe.
fn delay_in_bursts(candidate: &Candidate, probes: &[Signals]) -> Result<Option<usize>, Failure> {
    let mut longest = None;
    for (number, probe) in probes.iter().enumerate() {
        let output = candidate.play(probe)?;
        let inputs = heard(candidate, probe, &output)?;
        if inputs.len() == 2 && number >= FOR_ALL {
            continue;
        }
        for start in (MAX_LAG..BURST_SAMPLES - WINDOW).step_by(WINDOW / 2) {
            let found = correlations(&output, inputs, start);
            longest = longest.max(found.as_deref().and_then(late_lag));
        }
    }
    Ok(longest)
}

/// What the delay looked like in one scene, or in several.
#[derive(Default)]
pub struct SceneDelays {
    /// Moments at which the candidate played.
    windows: usize,
    /// For each microphone and lag, the sum over those moments of the squared correlation. It is
    /// squared because an algorithm may play one band upside down and another not.
    follows: Vec<Vec<f64>>,
    /// The longest delay over the limit that was clear at any moment.
    late: Option<usize>,
}

impl SceneDelays {
    /// For a candidate that was silent on every probe, so that its delay is only known
    /// from where it plays. `output` is what it played for this input.
    ///
    /// Scenes can't be compared with the output directly: speech resembles itself a few
    /// milliseconds later, and all microphones hear the same talkers. So the scene is
    /// played again with faint noise on each microphone, which resembles nothing else. What
    /// changes in the output is that noise, as late as the candidate plays it.
    pub fn measure(
        candidate: &Candidate,
        inputs: &Signals,
        output: &[f32],
        seed: u64,
    ) -> Result<Self, Failure> {
        let inputs = heard(candidate, inputs, output)?;
        let starts: Vec<usize> = (MAX_LAG..output.len().saturating_sub(WINDOW))
            .step_by(WINDOW / 2)
            .filter(|&start| {
                let window = |x: &[f32]| energy(&x[start..start + WINDOW]);
                let loudest = inputs.iter().map(|x| window(x)).fold(0.0, f64::max);
                window(output) >= AUDIBLE * loudest
            })
            .collect();
        if starts.is_empty() {
            return Ok(Self::default());
        }

        let mut rng = ChaCha8Rng::seed_from_u64(seed);
        let mut marks = Signals::default();
        let marked: Signals = std::array::from_fn(|m| {
            let Some(input) = inputs.get(m) else {
                return vec![0.0; output.len()];
            };
            let rms = (energy(input) / input.len() as f64).sqrt();
            let level = rms * libm::pow(10.0, MARK_DB / 20.0);
            let marked: Vec<f32> = input
                .iter()
                .map(|x| (x + (level * gaussian(&mut rng)) as f32).clamp(-1.0, 1.0))
                .collect();
            marks[m] = marked.iter().zip(input).map(|(a, b)| a - b).collect();
            marked
        });
        let marked = candidate.play(&marked)?;
        let change: Vec<f32> = marked.iter().zip(output).map(|(a, b)| a - b).collect();

        let mut delays = Self::default();
        for start in starts {
            delays.windows += 1;
            if let Some(found) = correlations(&change, &marks[..inputs.len()], start) {
                delays.late = delays.late.max(late_lag(&found));
                let square = |lags: Vec<f64>| lags.into_iter().map(|c| c * c).collect();
                let squares = found.into_iter().map(square).collect();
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

    fn add_follows(&mut self, other: Vec<Vec<f64>>) {
        self.follows
            .resize(self.follows.len().max(other.len()), Vec::new());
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
fn correlations(output: &[f32], inputs: &[Vec<f32>], start: usize) -> Option<Vec<Vec<f64>>> {
    let output = &output[start..start + WINDOW];
    let output_energy = energy(output);
    if output_energy == 0.0 {
        return None;
    }
    let against = |input: &Vec<f32>| -> Vec<f64> {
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
    };
    Some(inputs.iter().map(against).collect())
}

/// The delay in one window, if the output there clearly follows input that is too old.
fn late_lag(correlations: &[Vec<f64>]) -> Option<usize> {
    let strongest = |lags: std::ops::RangeInclusive<usize>| {
        correlations
            .iter()
            .flat_map(|found| lags.clone().map(|lag| (found[lag], lag)))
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
    let probe = PROBES[0].map(|db_spl| noise(&mut rng, samples, |_| db_spl));
    let half = probe.each_ref().map(|x| x[..samples / 2].to_vec());
    let short = sandbox.instructions(&half)?;
    let long = sandbox.instructions(&probe)?;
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
