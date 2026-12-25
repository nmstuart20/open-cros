//! Everything between the room and the ear except the algorithm (SPEC §5.2).
//!
//! Sound is in pascals. Inside the device, ±1.0 is digital full scale.

use std::f64::consts::{FRAC_1_SQRT_2, PI};

use cros_abi::{FS, MICS};
use rand_chacha::{
    ChaCha8Rng,
    rand_core::{Rng, SeedableRng},
};

use crate::oracle::ideal_mask;

/// Pressure at digital full scale, 120 dB SPL peak, for both the microphones and
/// the speaker. An algorithm with a gain of 1 therefore plays the deaf side at its
/// natural level. **Assumed.**
pub const FULL_SCALE_PA: f32 = 20.0;

/// Delay outside the algorithm: 3 ms (SPEC §6.3).
pub const FIXED_DELAY: usize = 48;

/// 85 dB SPL peak, the limit in docs/safety.md.
pub const CEILING_PA: f32 = 0.355_656;

/// Same as `kLimiterReleaseMs` in lib/cros_core.
const RELEASE_S: f64 = 0.1;

/// 26 dB SPL per microphone, from the Halo's T5838 (SPEC §5.1).
const SELF_NOISE_PA: f64 = 3.990_5e-4;

/// What each microphone hears, in the order of `cros_abi::Block`.
pub type Signals = [Vec<f32>; MICS];

/// Where the first two are in `Signals`.
pub const GOOD: usize = 0;
pub const DEAF: usize = 1;

/// Rendered sound at the good ear and at the microphones, noise at 0 dB SNR.
pub struct Stems {
    pub target_ear_good: Vec<f32>,
    pub noise_ear_good: Vec<f32>,
    pub target_mics: Signals,
    pub noise_mics: Signals,
}

impl Stems {
    /// The good ear with no device. Room sound reaches it whatever the device does.
    pub fn unaided(&self, snr_db: f64) -> Vec<f32> {
        mix(&self.target_ear_good, &self.noise_ear_good, snr_db)
    }

    /// O2's output, in digital full scale (see `oracle`).
    pub fn ideal_mask(&self, snr_db: f64, gain_db: f64) -> Vec<f32> {
        let silence = vec![0.0; self.noise_mics[DEAF].len()];
        let noise = mix(&silence, &self.noise_mics[DEAF], snr_db);
        let gain = libm::pow(10.0, gain_db / 20.0) / f64::from(FULL_SCALE_PA);
        ideal_mask(&self.target_mics[DEAF], &noise, gain)
            .into_iter()
            .map(|y| y.clamp(-1.0, 1.0))
            .collect()
    }

    /// What the microphones hear, in digital full scale. Their own noise is drawn one
    /// microphone after another, so each one's doesn't depend on how many follow.
    pub fn microphones(&self, snr_db: f64, seed: u32) -> Signals {
        let mut rng = ChaCha8Rng::seed_from_u64(u64::from(seed));
        std::array::from_fn(|m| {
            mix(&self.target_mics[m], &self.noise_mics[m], snr_db)
                .into_iter()
                .map(|x| {
                    let x = f64::from(x) + SELF_NOISE_PA * gaussian(&mut rng);
                    (x as f32 / FULL_SCALE_PA).clamp(-1.0, 1.0)
                })
                .collect()
        })
    }
}

fn mix(target: &[f32], noise: &[f32], snr_db: f64) -> Vec<f32> {
    let gain = libm::pow(10.0, -snr_db / 20.0) as f32;
    target
        .iter()
        .zip(noise)
        .map(|(t, n)| t + gain * n)
        .collect()
}

/// Adds the algorithm's output to the open ear, through the speaker, the limiter
/// and `delay` samples outside the algorithm, normally `FIXED_DELAY`.
pub fn aided(unaided: &[f32], output: &[f32], delay: usize) -> Vec<f32> {
    let mut device = Output::new();
    let device: Vec<f32> = output.iter().map(|&y| device.process(y)).collect();
    let delayed = std::iter::repeat_n(&0.0, delay).chain(&device);
    unaided.iter().zip(delayed).map(|(x, y)| x + y).collect()
}

/// Everything after the algorithm except the delay: from digital full scale to pascals at
/// the ear.
pub struct Output {
    speaker: Speaker,
    limiter: Limiter,
}

impl Output {
    pub fn new() -> Self {
        Self {
            speaker: Speaker::new(),
            limiter: Limiter::new(),
        }
    }

    pub fn process(&mut self, y: f32) -> f32 {
        self.limiter
            .process(self.speaker.process(y) * FULL_SCALE_PA)
    }
}

impl Default for Output {
    fn default() -> Self {
        Self::new()
    }
}

/// Flat from 200 Hz to 7 kHz. **Assumed** (SPEC §5.2).
struct Speaker([Biquad; 2]);

impl Speaker {
    fn new() -> Self {
        Self([Biquad::high_pass(200.0), Biquad::low_pass(7000.0)])
    }

    fn process(&mut self, x: f32) -> f32 {
        self.0
            .iter_mut()
            .fold(f64::from(x), |x, biquad| biquad.process(x)) as f32
    }
}

/// Second-order Butterworth section.
struct Biquad {
    b: [f64; 3],
    a: [f64; 2],
    state: [f64; 2],
}

impl Biquad {
    fn high_pass(cutoff_hz: f64) -> Self {
        Self::new(cutoff_hz, |cos| [1.0 + cos, -2.0 * (1.0 + cos), 1.0 + cos])
    }

    fn low_pass(cutoff_hz: f64) -> Self {
        Self::new(cutoff_hz, |cos| [1.0 - cos, 2.0 * (1.0 - cos), 1.0 - cos])
    }

    fn new(cutoff_hz: f64, twice_b: impl Fn(f64) -> [f64; 3]) -> Self {
        let w = 2.0 * PI * cutoff_hz / FS as f64;
        let cos = libm::cos(w);
        let alpha = libm::sin(w) * FRAC_1_SQRT_2;
        let a0 = 1.0 + alpha;
        Self {
            b: twice_b(cos).map(|b| b / 2.0 / a0),
            a: [-2.0 * cos / a0, (1.0 - alpha) / a0],
            state: [0.0; 2],
        }
    }

    fn process(&mut self, x: f64) -> f64 {
        let y = self.b[0] * x + self.state[0];
        self.state[0] = self.b[1] * x - self.a[0] * y + self.state[1];
        self.state[1] = self.b[2] * x - self.a[1] * y;
        y
    }
}

/// The firmware's `PeakLimiter` and the hard clip that follows it: instant attack,
/// exponential release, no lookahead.
pub struct Limiter {
    release: f32,
    envelope: f32,
}

impl Limiter {
    pub fn new() -> Self {
        Self {
            release: libm::exp(-1.0 / (RELEASE_S * FS as f64)) as f32,
            envelope: 0.0,
        }
    }

    pub fn process(&mut self, x: f32) -> f32 {
        self.envelope = x.abs().max(self.envelope * self.release);
        let gain = if self.envelope > CEILING_PA {
            CEILING_PA / self.envelope
        } else {
            1.0
        };
        (x * gain).clamp(-CEILING_PA, CEILING_PA)
    }
}

impl Default for Limiter {
    fn default() -> Self {
        Self::new()
    }
}

/// Standard normal, by the Box-Muller method.
pub fn gaussian(rng: &mut ChaCha8Rng) -> f64 {
    let mut unit = || (rng.next_u64() >> 11) as f64 / (1u64 << 53) as f64;
    let radius = libm::sqrt(-2.0 * libm::log(1.0 - unit()));
    radius * libm::cos(2.0 * PI * unit())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rms(x: &[f32]) -> f64 {
        let sum: f64 = x.iter().map(|&x| f64::from(x).powi(2)).sum();
        (sum / x.len() as f64).sqrt()
    }

    fn tone(hz: f64, amplitude: f32) -> Vec<f32> {
        (0..FS)
            .map(|n| amplitude * (2.0 * PI * hz * n as f64 / FS as f64).sin() as f32)
            .collect()
    }

    /// The device alone, with nothing in the room.
    fn device(output: &[f32]) -> Vec<f32> {
        aided(&vec![0.0; output.len()], output, FIXED_DELAY)
    }

    #[test]
    fn silent_output_leaves_the_ear_untouched() {
        let ear = tone(440.0, 0.1);
        assert_eq!(aided(&ear, &vec![0.0; ear.len()], FIXED_DELAY), ear);
    }

    #[test]
    fn sound_arrives_after_exactly_the_fixed_delay() {
        let mut click = vec![0.0; 200];
        click[0] = 0.001;
        let ear = device(&click);
        assert!(ear[..FIXED_DELAY].iter().all(|&y| y == 0.0));
        assert!(ear[FIXED_DELAY] > 0.0);
    }

    #[test]
    fn the_speaker_is_flat_in_its_band() {
        let level = |hz| {
            let ear = device(&tone(hz, 0.001));
            20.0 * (rms(&ear[2000..]) / (0.02 / 2f64.sqrt())).log10()
        };
        for hz in [400.0, 1000.0, 3000.0, 5000.0] {
            assert!(level(hz).abs() < 0.5, "{hz} Hz: {} dB", level(hz));
        }
        for hz in [200.0, 7000.0] {
            assert!((level(hz) + 3.0).abs() < 0.2, "{hz} Hz: {} dB", level(hz));
        }
        assert!(level(50.0) < -20.0);
    }

    #[test]
    fn nothing_gets_past_the_ceiling() {
        for hz in [300.0, 997.0, 6000.0] {
            let ear = device(&tone(hz, 1.0));
            let peak = ear.iter().fold(0f32, |peak, y| peak.max(y.abs()));
            assert!(peak <= CEILING_PA && peak > 0.9 * CEILING_PA, "{peak}");
        }
        let ceiling_db = 20.0 * (f64::from(CEILING_PA) / 20e-6).log10();
        assert!((ceiling_db - 85.0).abs() < 0.001);
    }

    /// The same level at every sample of a microphone.
    fn steady(levels: [f32; MICS]) -> Signals {
        levels.map(|level| vec![level; FS])
    }

    #[test]
    fn microphones_add_only_their_own_noise() {
        let mut target_mics = steady([0.0; MICS]);
        target_mics[DEAF] = tone(1000.0, 0.1);
        let stems = Stems {
            target_ear_good: vec![0.0; FS],
            noise_ear_good: vec![0.0; FS],
            target_mics,
            noise_mics: steady([0.0; MICS]),
        };
        let heard = stems.microphones(0.0, 7);
        for m in (0..MICS).filter(|&m| m != DEAF) {
            let self_noise_db = 20.0 * (rms(&heard[m]) * f64::from(FULL_SCALE_PA) / 20e-6).log10();
            assert!((self_noise_db - 26.0).abs() < 0.2, "{self_noise_db}");
            assert!(heard[..m].iter().all(|other| *other != heard[m]));
        }
        assert!((rms(&heard[DEAF]) * f64::from(FULL_SCALE_PA) - 0.1 / 2f64.sqrt()).abs() < 1e-3);

        assert_eq!(stems.microphones(0.0, 7), heard);
        assert_ne!(stems.microphones(0.0, 8)[GOOD], heard[GOOD]);
        // Neither self-noise nor the sound at a microphone reaches the open ear directly.
        assert!(stems.unaided(0.0).iter().all(|&x| x == 0.0));
    }

    #[test]
    fn snr_scales_the_noise() {
        let levels = [0.2, 0.4, 0.3, 0.5, 0.6];
        let stems = Stems {
            target_ear_good: vec![0.0; FS],
            noise_ear_good: vec![0.1; FS],
            target_mics: steady([0.0; MICS]),
            noise_mics: steady(levels),
        };
        assert!((stems.unaided(20.0)[0] - 0.01).abs() < 1e-7);
        assert!((stems.unaided(-6.0)[0] - 0.1995).abs() < 1e-4);

        // Each microphone hears its own stem.
        for (heard, level) in stems.microphones(20.0, 7).iter().zip(levels) {
            let expected = f64::from(level) / 10.0;
            assert!((rms(heard) * f64::from(FULL_SCALE_PA) - expected).abs() < 1e-4);
        }
    }
}
