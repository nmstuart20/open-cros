//! O2: a rough ceiling for filtering, which cheats by using the clean stems (SPEC §8).
//!
//! It plays the deaf-side microphone through an ideal Wiener mask: in each 32 ms
//! frame, every frequency is kept in proportion to how much of it is target speech.
//! It also looks ahead, which no candidate can.

use std::f64::consts::PI;

use rustfft::{FftPlanner, num_complex::Complex};

const FRAME: usize = 512;
const HOP: usize = FRAME / 2;

/// `target` with `noise` added, after the ideal mask, times `gain`.
pub fn ideal_mask(target: &[f32], noise: &[f32], gain: f64) -> Vec<f32> {
    assert_eq!(target.len(), noise.len());
    let mut planner = FftPlanner::<f64>::new();
    let (forward, inverse) = (
        planner.plan_fft_forward(FRAME),
        planner.plan_fft_inverse(FRAME),
    );
    // Applied twice, overlapping frames then add up to exactly 1.
    let window: Vec<f64> = (0..FRAME)
        .map(|n| libm::sin(PI * n as f64 / FRAME as f64))
        .collect();
    let spectrum = |x: &[f32], start: isize| -> Vec<Complex<f64>> {
        let mut frame: Vec<Complex<f64>> = (0..FRAME)
            .map(|n| {
                let x = start
                    .checked_add_unsigned(n)
                    .and_then(|i| x.get(usize::try_from(i).ok()?))
                    .copied()
                    .unwrap_or(0.0);
                Complex::from(f64::from(x) * window[n])
            })
            .collect();
        forward.process(&mut frame);
        frame
    };

    let mut output = vec![0.0; target.len() + 2 * FRAME];
    for frame in 0..=target.len().div_ceil(HOP) {
        let start = (frame * HOP) as isize - HOP as isize;
        let (target, noise) = (spectrum(target, start), spectrum(noise, start));
        let mut masked: Vec<Complex<f64>> = target
            .iter()
            .zip(&noise)
            .map(|(t, n)| (t + n) * (t.norm_sqr() / (t.norm_sqr() + n.norm_sqr() + 1e-30)))
            .collect();
        inverse.process(&mut masked);
        for (n, y) in masked.iter().enumerate() {
            output[frame * HOP + n] += gain * y.re * window[n] / FRAME as f64;
        }
    }
    output[HOP..HOP + target.len()]
        .iter()
        .map(|&y| y as f32)
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(hz: f64) -> Vec<f32> {
        (0..5000)
            .map(|n| (2.0 * PI * hz * f64::from(n) / 16_000.0).sin() as f32)
            .collect()
    }

    #[test]
    fn without_noise_nothing_changes() {
        let target = tone(1000.0);
        let output = ideal_mask(&target, &vec![0.0; 5000], 2.0);
        for (y, x) in output.iter().zip(&target) {
            assert!((y - 2.0 * x).abs() < 1e-5);
        }
    }

    #[test]
    fn noise_at_another_frequency_is_removed() {
        let (target, noise) = (tone(1000.0), tone(3000.0));
        let error: f32 = ideal_mask(&target, &noise, 1.0)[1000..4000]
            .iter()
            .zip(&target[1000..])
            .map(|(y, x)| (y - x).abs())
            .fold(0.0, f32::max);
        assert!(error < 0.01, "{error}");
    }
}
