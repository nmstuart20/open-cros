//! Reviewed building blocks that candidates may use.
//!
//! Constructors are `const` because `Algo::new` must be.
#![no_std]
#![forbid(unsafe_code)]

use cros_abi::{BLOCK, FS};

/// Second-order Butterworth filter.
#[derive(Clone, Copy, Debug)]
pub struct Biquad {
    b: [f32; 3],
    a: [f32; 2],
    state: [f32; 2],
}

impl Biquad {
    pub const fn low_pass(cutoff_hz: f32) -> Self {
        let (sin, cos) = sin_cos(angle(cutoff_hz));
        Self::new([(1.0 - cos) / 2.0, 1.0 - cos, (1.0 - cos) / 2.0], sin, cos)
    }

    pub const fn high_pass(cutoff_hz: f32) -> Self {
        let (sin, cos) = sin_cos(angle(cutoff_hz));
        Self::new([(1.0 + cos) / 2.0, -1.0 - cos, (1.0 + cos) / 2.0], sin, cos)
    }

    const fn new(b: [f64; 3], sin: f64, cos: f64) -> Self {
        let alpha = sin * core::f64::consts::FRAC_1_SQRT_2;
        let a0 = 1.0 + alpha;
        Self {
            b: [(b[0] / a0) as f32, (b[1] / a0) as f32, (b[2] / a0) as f32],
            a: [(-2.0 * cos / a0) as f32, ((1.0 - alpha) / a0) as f32],
            state: [0.0; 2],
        }
    }

    pub fn process(&mut self, x: f32) -> f32 {
        let y = self.b[0] * x + self.state[0];
        self.state[0] = self.b[1] * x - self.a[0] * y + self.state[1];
        self.state[1] = self.b[2] * x - self.a[1] * y;
        y
    }
}

/// Moves toward its input by a fixed share each step.
#[derive(Clone, Copy, Debug)]
pub struct Smoother {
    share: f32,
    pub value: f32,
}

impl Smoother {
    /// `steps` is the time constant, in calls to `process`.
    pub const fn new(steps: f32, start: f32) -> Self {
        Self {
            share: 1.0 / (1.0 + steps),
            value: start,
        }
    }

    pub fn process(&mut self, x: f32) -> f32 {
        self.value += self.share * (x - self.value);
        self.value
    }
}

/// Estimates steady background noise under speech: follows the level down at once
/// and up slowly, so the pauses between words set it.
#[derive(Clone, Copy, Debug)]
pub struct NoiseFloor {
    power: Smoother,
    rise_db: f32,
    floor_db: f32,
}

impl NoiseFloor {
    pub const fn new(rise_db_per_s: f32) -> Self {
        Self {
            power: Smoother::new(20.0, 0.0),
            rise_db: rise_db_per_s * BLOCK as f32 / FS as f32,
            floor_db: f32::INFINITY,
        }
    }

    /// Takes the next block and returns the floor in dB re full scale.
    pub fn process(&mut self, x: &[f32; BLOCK]) -> f32 {
        let power = x.iter().map(|x| x * x).sum::<f32>() / BLOCK as f32;
        if self.floor_db == f32::INFINITY {
            self.power.value = power;
        }
        // The tiny constant keeps digital silence finite, at -120 dB.
        let level_db = 10.0 * libm::log10f(self.power.process(power) + 1e-12);
        self.floor_db = level_db.min(self.floor_db + self.rise_db);
        self.floor_db
    }
}

/// Fourier transform of `N` complex numbers, in place. `N` must be a power of two.
///
/// Two real signals fit into one transform, as its real and imaginary parts. Make it a
/// `const`, so that its table doesn't count as state.
pub struct Fft<const N: usize> {
    /// cos and sin of pi k / half, for k below half. They start at `half`, which is every
    /// power of two below N, so that each step reads its own in a row.
    cos: [f32; N],
    sin: [f32; N],
}

impl<const N: usize> Fft<N> {
    #[allow(clippy::new_without_default)]
    pub const fn new() -> Self {
        assert!(N.is_power_of_two() && N >= 2);
        let (mut cos, mut sin) = ([0.0; N], [0.0; N]);
        let mut k = 0;
        while k < N / 2 {
            let (s, c) = sin_cos(2.0 * core::f64::consts::PI * k as f64 / N as f64);
            // The step with `half` uses every (N / 2 / half)th of these angles.
            let (mut half, mut at) = (N / 2, k);
            loop {
                (cos[half + at], sin[half + at]) = (c as f32, s as f32);
                if at % 2 == 1 || half == 1 {
                    break;
                }
                (half, at) = (half / 2, at / 2);
            }
            k += 1;
        }
        Self { cos, sin }
    }

    pub fn forward(&self, re: &mut [f32; N], im: &mut [f32; N]) {
        let shift = usize::BITS - N.trailing_zeros();
        for i in 0..N {
            let j = i.reverse_bits() >> shift;
            if i < j {
                re.swap(i, j);
                im.swap(i, j);
            }
        }
        // The first two steps together, because loops this short cost more than their content.
        let mut half = 1;
        if N >= 4 {
            let (cos, sin) = (self.cos[3], self.sin[3]);
            for (re, im) in re.as_chunks_mut().0.iter_mut().zip(im.as_chunks_mut().0) {
                let ([r0, r1, r2, r3], [i0, i1, i2, i3]) = (*re, *im);
                let (a, b) = ([r0 + r1, i0 + i1], [r0 - r1, i0 - i1]);
                let (c, d) = ([r2 + r3, i2 + i3], [r2 - r3, i2 - i3]);
                let (x, y) = (d[0] * cos + d[1] * sin, d[1] * cos - d[0] * sin);
                *re = [a[0] + c[0], b[0] + x, a[0] - c[0], b[0] - x];
                *im = [a[1] + c[1], b[1] + y, a[1] - c[1], b[1] - y];
            }
            half = 4;
        }
        while half < N {
            let (cos, sin) = (&self.cos[half..2 * half], &self.sin[half..2 * half]);
            for (re, im) in re
                .chunks_exact_mut(2 * half)
                .zip(im.chunks_exact_mut(2 * half))
            {
                let (re_a, re_b) = re.split_at_mut(half);
                let (im_a, im_b) = im.split_at_mut(half);
                // Slices of one length, so that the compiler can do several k at once.
                let (re_b, im_a, im_b) = (&mut re_b[..half], &mut im_a[..half], &mut im_b[..half]);
                for k in 0..half {
                    let x = re_b[k] * cos[k] + im_b[k] * sin[k];
                    let y = im_b[k] * cos[k] - re_b[k] * sin[k];
                    (re_b[k], im_b[k]) = (re_a[k] - x, im_a[k] - y);
                    (re_a[k], im_a[k]) = (re_a[k] + x, im_a[k] + y);
                }
            }
            half *= 2;
        }
    }

    /// Undoes `forward`.
    pub fn inverse(&self, re: &mut [f32; N], im: &mut [f32; N]) {
        self.forward(im, re);
        for x in re.iter_mut().chain(im) {
            *x /= N as f32;
        }
    }
}

const fn angle(cutoff_hz: f32) -> f64 {
    2.0 * core::f64::consts::PI * cutoff_hz as f64 / FS as f64
}

/// `(sin, cos)` for angles from 0 to pi, for tables. The library versions are not `const`.
pub const fn sin_cos(x: f64) -> (f64, f64) {
    let (mut sin, mut cos) = (0.0, 0.0);
    let mut term = 1.0; // x^n / n!, with the sign of the series
    let mut n = 0;
    while n < 30 {
        if n % 2 == 0 {
            cos += term;
            term *= x / (n + 1) as f64;
        } else {
            sin += term;
            term *= -x / (n + 1) as f64;
        }
        n += 1;
    }
    (sin, cos)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn gain_db(mut filter: Biquad, hz: f64) -> f64 {
        let mut energy = 0.0;
        for n in 0..2 * FS {
            let x = libm::sin(2.0 * core::f64::consts::PI * hz * n as f64 / FS as f64);
            let y = f64::from(filter.process(x as f32));
            if n >= FS {
                energy += 2.0 * y * y / FS as f64;
            }
        }
        10.0 * libm::log10(energy)
    }

    #[test]
    fn series_matches_the_library() {
        for i in 0..=100 {
            let x = core::f64::consts::PI * f64::from(i) / 100.0;
            let (sin, cos) = sin_cos(x);
            assert!((sin - libm::sin(x)).abs() < 1e-12);
            assert!((cos - libm::cos(x)).abs() < 1e-12);
        }
    }

    #[test]
    fn fft_matches_the_definition_and_its_inverse() {
        const N: usize = 64;
        const FFT: Fft<N> = Fft::new();
        let signal = |step: usize| -> [f32; N] {
            core::array::from_fn(|n| (n * step % 17) as f32 / 17.0 - 0.4)
        };
        let (a, b) = (signal(5), signal(11));
        let (mut re, mut im) = (a, b);
        FFT.forward(&mut re, &mut im);
        for k in 0..N {
            let (mut x, mut y) = (0.0, 0.0);
            for n in 0..N {
                let turn = -2.0 * core::f64::consts::PI * (k * n % N) as f64 / N as f64;
                let (sin, cos) = (libm::sin(turn), libm::cos(turn));
                x += f64::from(a[n]) * cos - f64::from(b[n]) * sin;
                y += f64::from(a[n]) * sin + f64::from(b[n]) * cos;
            }
            assert!((f64::from(re[k]) - x).abs() < 1e-5);
            assert!((f64::from(im[k]) - y).abs() < 1e-5);
        }
        FFT.inverse(&mut re, &mut im);
        for n in 0..N {
            assert!((re[n] - a[n]).abs() < 1e-6 && (im[n] - b[n]).abs() < 1e-6);
        }
    }

    #[test]
    fn filters_pass_and_stop_the_right_sides() {
        for cutoff in [300.0, 1500.0, 5000.0] {
            let hz = f64::from(cutoff);
            for filter in [Biquad::low_pass(cutoff), Biquad::high_pass(cutoff)] {
                assert!((gain_db(filter, hz) + 3.01).abs() < 0.05);
            }
            assert!(gain_db(Biquad::low_pass(cutoff), hz / 4.0).abs() < 0.1);
            assert!(gain_db(Biquad::high_pass(cutoff), hz / 4.0) < -22.0);
        }
        assert!(gain_db(Biquad::low_pass(1000.0), 4000.0) < -22.0);
    }

    #[test]
    fn smoother_settles_at_its_time_constant() {
        let mut smoother = Smoother::new(100.0, 0.0);
        for _ in 0..100 {
            smoother.process(1.0);
        }
        assert!((smoother.value - 0.632).abs() < 0.01);
    }

    #[test]
    fn noise_floor_ignores_speech_and_follows_noise() {
        let block = |db: f32| [libm::powf(10.0, db / 20.0); BLOCK];
        let mut floor = NoiseFloor::new(3.0);
        // Noise at -60 dB under words at -30 dB, 200 ms on and 200 ms off.
        for n in 0..3000 {
            floor.process(&block(if n / 200 % 2 == 0 { -30.0 } else { -60.0 }));
        }
        let under_speech = floor.process(&block(-60.0));
        assert!((under_speech + 60.0).abs() < 1.5, "{under_speech}");

        for _ in 0..400 {
            floor.process(&block(-80.0));
        }
        let after_drop = floor.process(&block(-80.0));
        assert!((after_drop + 80.0).abs() < 1.5, "{after_drop}");
        assert!(floor.process(&[0.0; BLOCK]).is_finite());
    }
}
