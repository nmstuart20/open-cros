//! The last steps before the speaker. No algorithm can get around them (docs/safety.md).
use cros_abi::{BLOCK, FS, Out};

use crate::{FULL_SCALE_PA, Played, samples};

/// 85 dB SPL, the loudest peak allowed at the ear. **Never raise it.**
pub const CEILING_PA: f32 = 0.355_656;

/// How loud the converter's largest number is at the ear. **Assumed, not measured:**
/// a peak of 125 dB SPL. The headphone chip gives about 1 V at most, and `codec.c` turns
/// that down by 12 dB. Even very sensitive earphones, with 130 dB SPL for 1 V, stay below.
/// Others are just quieter. Replace it only with a measurement (docs/safety.md).
pub const LOUDEST_PA: f32 = 35.565_6;

const RELEASE_S: f32 = 0.1;
/// Turning on takes 50 ms, so that it doesn't start with a click.
const RISE: f32 = 1.0 / samples(50) as f32;

/// Instant attack, exponential release, then a hard limit. The simulator has the same.
pub struct Limiter {
    envelope: f32,
}

impl Limiter {
    pub const fn new() -> Self {
        Self { envelope: 0.0 }
    }

    pub fn process(&mut self, x: f32) -> f32 {
        // exp(-1 / samples), which can't be worked out in a constant.
        const STEP: f64 = 1.0 / (RELEASE_S as f64 * FS as f64);
        const RELEASE: f32 =
            (1.0 - STEP * (1.0 - STEP / 2.0 * (1.0 - STEP / 3.0 * (1.0 - STEP / 4.0)))) as f32;
        self.envelope = x.abs().max(self.envelope * RELEASE);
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

/// Starts silent.
pub struct Output {
    limiter: Limiter,
    on: bool,
    /// From 0 to 1.
    volume: f32,
}

impl Output {
    pub const fn new() -> Self {
        Self {
            limiter: Limiter::new(),
            on: false,
            volume: 0.0,
        }
    }

    pub fn press(&mut self) {
        self.on = !self.on;
        self.volume = 0.0;
    }

    pub fn fault(&mut self) {
        self.on = false;
        self.volume = 0.0;
    }

    pub fn is_on(&self) -> bool {
        self.on
    }

    pub fn play(&mut self, y: &Out, played: &mut Played) {
        const STEPS_PER_PA: f32 = 8_388_608.0 / LOUDEST_PA;
        for n in 0..BLOCK {
            if self.on {
                self.volume = (self.volume + RISE).min(1.0);
            }
            // Never multiplied with a volume of zero, which would let NaN through.
            let x = if self.on { y[n] * self.volume } else { 0.0 };
            let x = self.limiter.process(x * FULL_SCALE_PA);
            played[n] = [(x * STEPS_PER_PA) as i32; 2];
        }
    }
}

impl Default for Output {
    fn default() -> Self {
        Self::new()
    }
}
