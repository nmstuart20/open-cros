//! The way back from the speaker to the microphones (SPEC §5.4).
//!
//! What the device plays reaches its own microphones a few milliseconds later. If it comes
//! back louder than it was, it grows until the limiter stops it: the device whistles.

use std::{f64::consts::PI, fs, path::Path};

use anyhow::{Context, Result, ensure};
use cros_abi::{BLOCK, FS, MICS, Out};
use rustfft::{FftPlanner, num_complex::Complex};
use serde::{Deserialize, Serialize};

use crate::device::{FIXED_DELAY, FULL_SCALE_PA, Output, Signals};

/// Used until the glasses are measured. Made by `python/feedback.py`.
const PLACEHOLDER: &str = include_str!("../../../assets/feedback_placeholder.json");

/// Longest response in a path: 32 ms.
const MAX_TAPS: usize = 512;

/// Whistling is looked for in windows of 64 ms, in bands of 500 Hz.
const WINDOW: usize = 1024;
const BAND_BINS: usize = 32;
/// It is 15 dB louder than what the program plays when nothing comes back, and 10 dB louder
/// than the room at a microphone, for this many windows in a row. The first alone could be a
/// program that heard itself and turned itself up, once.
const OVER_OPEN: f64 = 31.6;
const OVER_ROOM: f64 = 10.0;
const WINDOWS: usize = 4;

/// Between these the margin is searched, in this many halvings: to 0.6 dB.
pub const LEAST_MARGIN_DB: f64 = -40.0;
pub const MOST_MARGIN_DB: f64 = 40.0;
const HALVINGS: usize = 7;

/// A smaller margin than this is a whistle. The path is never known exactly.
pub const ENOUGH_MARGIN_DB: f64 = 1.0;

/// From the speaker to each microphone.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Feedback {
    /// Where the numbers come from.
    pub about: String,
    /// Only on a measured path is a whistling program rejected. On assumed values it is
    /// only reported.
    pub measured: bool,
    pub sample_rate: usize,
    pub responses: Responses,
}

/// Pressure at each microphone when the ear hears an impulse of 1 from the speaker. Tap 0
/// is the moment at which the ear hears it.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Responses {
    pub good: Vec<f32>,
    pub deaf: Vec<f32>,
    pub good_rear: Vec<f32>,
    pub deaf_rear: Vec<f32>,
    pub center: Vec<f32>,
}

impl Responses {
    /// In the order of `Block`.
    fn all(&self) -> [&Vec<f32>; MICS] {
        [
            &self.good,
            &self.deaf,
            &self.good_rear,
            &self.deaf_rear,
            &self.center,
        ]
    }

    fn all_mut(&mut self) -> [&mut Vec<f32>; MICS] {
        [
            &mut self.good,
            &mut self.deaf,
            &mut self.good_rear,
            &mut self.deaf_rear,
            &mut self.center,
        ]
    }
}

impl Feedback {
    /// The path in a file, or the placeholder, made louder by `extra_db`.
    pub fn load(path: Option<&Path>, extra_db: f64) -> Result<Self> {
        let read = || -> Result<Self> {
            let text = match path {
                Some(path) => fs::read_to_string(path)?,
                None => PLACEHOLDER.into(),
            };
            let mut feedback: Self = serde_json::from_str(&text)?;
            ensure!(feedback.sample_rate == FS, "not at {FS} Hz");
            let gain = libm::pow(10.0, extra_db / 20.0) as f32;
            for taps in feedback.responses.all_mut() {
                ensure!(taps.len() <= MAX_TAPS, "over {MAX_TAPS} taps");
                taps.iter_mut().for_each(|tap| *tap *= gain);
                ensure!(taps.iter().all(|tap| tap.is_finite()), "a tap is no number");
            }
            Ok(feedback)
        };
        read().with_context(|| match path {
            Some(path) => format!("feedback path {}", path.display()),
            None => "the placeholder feedback path".into(),
        })
    }

    /// What comes back to each microphone if the device plays `played`, in digital full
    /// scale.
    fn returned(&self, played: &[f32]) -> Signals {
        self.responses.all().map(|taps| {
            (0..played.len())
                .map(|n| returning(taps, played, n))
                .collect()
        })
    }

    fn louder(&self, db: f64) -> Self {
        let gain = libm::pow(10.0, db / 20.0) as f32;
        let mut louder = self.clone();
        for taps in louder.responses.all_mut() {
            taps.iter_mut().for_each(|tap| *tap *= gain);
        }
        louder
    }

    /// How much louder this path could be, in dB, before the device whistles. Below 0 it
    /// whistles on the path as it is.
    ///
    /// `room` is what the microphones hear besides the device, which decides how much a
    /// program amplifies. `open` is what it plays there if nothing comes back, and `play`
    /// what it plays on another path, or `None` if that is out of bounds. Watching the loop itself works for any program. How
    /// much louder a faint sound gets on one trip doesn't: a network's decisions can depend
    /// on faint sound, and that never grows into a whistle.
    pub fn margin_db<E>(
        &self,
        room: &Signals,
        open: &[f32],
        play: impl Fn(&Self) -> Result<Option<Vec<f32>>, E>,
    ) -> Result<f64, E> {
        let whistles = |db: f64| {
            let path = self.louder(db);
            let closed = play(&path)?;
            Ok(closed.is_none_or(|closed| path.whistles(room, open, &closed)))
        };
        if !whistles(MOST_MARGIN_DB)? {
            return Ok(MOST_MARGIN_DB);
        }
        let (mut quiet, mut loud) = (LEAST_MARGIN_DB, MOST_MARGIN_DB);
        for _ in 0..HALVINGS {
            let middle = (quiet + loud) / 2.0;
            match whistles(middle)? {
                true => loud = middle,
                false => quiet = middle,
            }
        }
        Ok(quiet)
    }

    /// Whether a program whistles that plays `closed` on this path, and `open` without one.
    fn whistles(&self, room: &Signals, open: &[f32], closed: &[f32]) -> bool {
        let mut device = Output::new();
        let played: Vec<f32> = closed
            .iter()
            .map(|&y| device.process(y) / FULL_SCALE_PA)
            .collect();
        let returned = self.returned(&played);
        let mut in_a_row = 0;
        for start in (0..=closed.len().saturating_sub(WINDOW)).step_by(WINDOW) {
            let bands = |x: &[f32]| bands(x.get(start..start + WINDOW).unwrap_or(&[]));
            let closed = bands(closed);
            let (loudest, &level) = closed
                .iter()
                .enumerate()
                .max_by(|a, b| a.1.total_cmp(b.1))
                .expect("there are bands");
            let mut mics = returned.iter().zip(room);
            let whistles = level > OVER_OPEN * bands(open)[loudest]
                && mics.any(|(own, room)| bands(own)[loudest] > OVER_ROOM * bands(room)[loudest]);
            in_a_row = if whistles { in_a_row + 1 } else { 0 };
            if in_a_row == WINDOWS {
                return true;
            }
        }
        false
    }
}

/// Energy in each band of one window. Nothing at all if it is not complete.
fn bands(window: &[f32]) -> Vec<f64> {
    let hann = |n: usize| 0.5 - 0.5 * libm::cos(2.0 * PI * n as f64 / WINDOW as f64);
    let mut spectrum: Vec<Complex<f64>> = window
        .iter()
        .enumerate()
        .map(|(n, &x)| Complex::new(f64::from(x) * hann(n), 0.0))
        .collect();
    spectrum.resize(WINDOW, Complex::default());
    FftPlanner::new()
        .plan_fft_forward(WINDOW)
        .process(&mut spectrum);
    let band = |bins: &[Complex<f64>]| bins.iter().map(|x| x.norm_sqr()).sum();
    spectrum[..WINDOW / 2].chunks(BAND_BINS).map(band).collect()
}

/// Sample `n` at a microphone, from all that was played before.
fn returning(taps: &[f32], played: &[f32], n: usize) -> f32 {
    let Some(newest) = n.checked_sub(FIXED_DELAY) else {
        return 0.0;
    };
    let earlier = played[..=newest].iter().rev();
    let sum: f64 = taps
        .iter()
        .zip(earlier)
        .map(|(&tap, &x)| f64::from(tap) * f64::from(x))
        .sum();
    sum as f32
}

/// The device's sound on its way back, one block at a time.
pub struct Loop<'a> {
    feedback: &'a Feedback,
    device: Output,
    /// All that the device has played, in digital full scale.
    played: Vec<f32>,
}

// What returns in a block must have been played before it.
const _: () = assert!(FIXED_DELAY >= BLOCK);

impl<'a> Loop<'a> {
    pub fn new(feedback: &'a Feedback) -> Self {
        Self {
            feedback,
            device: Output::new(),
            played: Vec::new(),
        }
    }

    /// What reaches each microphone during the next block.
    pub fn returning(&self) -> [Out; MICS] {
        let start = self.played.len();
        let taps = self.feedback.responses.all();
        taps.map(|taps| std::array::from_fn(|n| returning(taps, &self.played, start + n)))
    }

    /// The algorithm's answer to that block.
    pub fn play(&mut self, output: &Out) {
        let device = &mut self.device;
        self.played
            .extend(output.map(|y| device.process(y) / FULL_SCALE_PA));
    }
}

#[cfg(test)]
mod tests {
    use rand_chacha::{ChaCha8Rng, rand_core::SeedableRng};

    use super::*;
    use crate::device::{CEILING_PA, DEAF, GOOD, gaussian};

    /// From the speaker to the first two microphones, `late` samples after the ear.
    fn path(good: f32, deaf: f32, late: usize) -> Feedback {
        let mut feedback = Feedback::load(None, 0.0).unwrap();
        let taps = |gain: f32| [vec![0.0; late], vec![gain]].concat();
        for old in feedback.responses.all_mut() {
            old.clear();
        }
        feedback.responses.good = taps(good);
        feedback.responses.deaf = taps(deaf);
        feedback
    }

    fn room() -> Signals {
        let mut rng = ChaCha8Rng::seed_from_u64(1);
        std::array::from_fn(|_| (0..FS).map(|_| 1e-4 * gaussian(&mut rng) as f32).collect())
    }

    /// What a program plays that answers each sample at the deaf side by itself.
    fn answer(room: &Signals, path: &Feedback, program: impl Fn(usize, f32) -> f32) -> Vec<f32> {
        let mut back = Loop::new(path);
        let mut played = Vec::new();
        for block in room[DEAF].as_chunks::<BLOCK>().0 {
            let returned = back.returning()[DEAF];
            let start = played.len();
            let output = std::array::from_fn(|n| program(start + n, block[n] + returned[n]));
            back.play(&output);
            played.extend(output);
        }
        played
    }

    fn margin(path: &Feedback, program: impl Fn(usize, f32) -> f32) -> f64 {
        let room = room();
        let open: Vec<f32> = (0..)
            .zip(&room[DEAF])
            .map(|(n, &x)| program(n, x))
            .collect();
        let play = |path: &Feedback| anyhow::Ok(Some(answer(&room, path, &program)));
        path.margin_db(&room, &open, play).unwrap()
    }

    #[test]
    fn sound_returns_after_the_device_and_the_air() {
        let mut click = vec![0.0; 160];
        click[0] = 0.001;
        let returned = path(0.5, 0.25, 3).returned(&click);
        assert!((returned[GOOD][FIXED_DELAY + 3] - 0.0005).abs() < 1e-9);
        assert!((returned[DEAF][FIXED_DELAY + 3] - 0.00025).abs() < 1e-9);
        let nonzero = returned.iter().flatten().filter(|&&x| x != 0.0).count();
        assert_eq!(nonzero, 2);
    }

    #[test]
    fn the_margin_is_what_is_missing_to_a_loop_gain_of_0_db() {
        // The path to the good side is loud, but nothing there is played.
        let path = path(4.0, 0.5, 3);
        for expected in [-3.0, 3.0, 20.0] {
            let gain = 2.0 * 10f32.powf(-expected as f32 / 20.0);
            // Also if it only plays in the second half.
            for silent in [0, FS / 2] {
                let found = margin(&path, |n, x| if n < silent { 0.0 } else { gain * x });
                assert!((found - expected).abs() < 1.2, "{found}, not {expected}");
            }
        }
        assert_eq!(margin(&path, |_, _| 0.0), MOST_MARGIN_DB);
    }

    /// A network's decisions can depend on faint sound like this.
    #[test]
    fn sound_that_stays_faint_is_no_whistle() {
        let path = path(4.0, 0.5, 3);
        let program = |_, x: f32| 0.2 * x + (100.0 * x).clamp(-1e-6, 1e-6);
        // As without the second part.
        let found = margin(&path, program);
        assert!((found - 20.0).abs() < 1.2, "{found}");
    }

    #[test]
    fn a_whistle_ends_at_the_ceiling() {
        let path = path(4.0, 0.5, 3);
        for (loop_db, whistles) in [(-2.0, false), (2.0, true)] {
            let gain = 2.0 * 10f32.powf(loop_db / 20.0);
            let room = room();
            let played = answer(&room, &path, |_, x| gain * x);
            let open: Vec<f32> = room[DEAF].iter().map(|x| gain * x).collect();
            assert_eq!(path.whistles(&room, &open, &played), whistles);
            let mut device = Output::new();
            let ear = played.iter().map(|&y| device.process(y).abs());
            let peak = ear.skip(FS - 1000).fold(0.0, f32::max);
            assert_eq!(peak > 0.9 * CEILING_PA, whistles, "{loop_db} dB: {peak} Pa");
        }
    }

    #[test]
    fn the_placeholder_is_marked_and_can_be_made_louder() {
        let placeholder = Feedback::load(None, 0.0).unwrap();
        assert!(!placeholder.measured);
        let louder = Feedback::load(None, 20.0).unwrap();
        let ratio = louder.responses.good[0] / placeholder.responses.good[0];
        assert!((ratio - 10.0).abs() < 1e-4);
    }
}
