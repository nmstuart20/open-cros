// EVOLVE-BLOCK-START
// Better-ear combining: each band of the deaf side is added with the gain a maximal-ratio
// combiner would give it, and only when that gain says the deaf side is clearly the better one.
use cros_abi::{BLOCK, Block, Out};
use cros_dsp::Biquad;

const BANDS: usize = 4;

/// Share of each new block in the short-term power (about 10 ms).
const POWER_SHARE: f32 = 0.1;
/// Noise floor growth per block, about 3 dB/s.
const FLOOR_RISE: f32 = 1.00069;
/// Blocks at the start during which the filters settle and the floor follows the power.
const WARMUP_BLOCKS: u32 = 40;
/// Smallest speech estimate, as a share of the noise floor.
const SPEECH_MIN: f32 = 0.25;
/// Ideal combining gain where a band starts to open, and where it is fully open.
const GATE_OPEN: f32 = 1.5;
const GATE_FULL: f32 = 3.5;
/// Largest level of an open band.
const GAIN_MAX: f32 = 1.8;
/// How many noise floors are subtracted to turn down pauses.
const OVERSUBTRACT: f32 = 1.8;
/// Share of the gain step taken per block when opening and closing.
const ATTACK: f32 = 0.3;
const RELEASE: f32 = 0.06;

/// One band at one microphone.
#[derive(Clone, Copy)]
struct Side {
    high_pass: Biquad,
    low_pass: Biquad,
    power: f32,
    floor: f32,
}

impl Side {
    const fn new(low_hz: f32, high_hz: f32) -> Self {
        Self {
            high_pass: Biquad::high_pass(low_hz),
            low_pass: Biquad::low_pass(high_hz),
            power: 0.0,
            floor: 0.0,
        }
    }

    /// Filters the block into `out` and updates the power and noise floor.
    fn process(&mut self, x: &[f32; BLOCK], out: &mut [f32; BLOCK], warming: bool) {
        let mut sum = 0.0;
        for n in 0..BLOCK {
            out[n] = self.low_pass.process(self.high_pass.process(x[n]));
            sum += out[n] * out[n];
        }
        self.power += POWER_SHARE * (sum / BLOCK as f32 + 1e-12 - self.power);
        self.floor = if warming {
            self.power
        } else {
            self.power.min(self.floor * FLOOR_RISE)
        };
    }

    /// Speech power above the noise floor, never zero.
    fn speech(&self) -> f32 {
        (self.power - self.floor).max(SPEECH_MIN * self.floor)
    }
}

#[derive(Clone, Copy)]
struct Band {
    good: Side,
    deaf: Side,
    gain: f32,
    /// The sign alternates so neighbouring bands don't cancel at crossovers.
    sign: f32,
}

impl Band {
    const fn new(low_hz: f32, high_hz: f32, sign: f32) -> Self {
        Self {
            good: Side::new(low_hz, high_hz),
            deaf: Side::new(low_hz, high_hz),
            gain: 0.0,
            sign,
        }
    }
}

pub struct Algo {
    bands: [Band; BANDS],
    blocks: u32,
}

impl Algo {
    pub const fn new() -> Self {
        Self {
            bands: [
                Band::new(600.0, 1200.0, 1.0),
                Band::new(1200.0, 2100.0, -1.0),
                Band::new(2100.0, 3600.0, 1.0),
                Band::new(3600.0, 6500.0, -1.0),
            ],
            blocks: 0,
        }
    }

    pub fn process(&mut self, x: &Block, y: &mut Out) {
        let warming = self.blocks < WARMUP_BLOCKS;
        self.blocks = self.blocks.saturating_add(1);
        *y = [0.0; BLOCK];
        for band in self.bands.iter_mut() {
            let mut good = [0.0; BLOCK];
            let mut deaf = [0.0; BLOCK];
            band.good.process(&x.good, &mut good, warming);
            band.deaf.process(&x.deaf, &mut deaf, warming);

            // Maximal-ratio gain: speech amplitude ratio times inverse noise power ratio.
            let ideal = libm::sqrtf(band.deaf.speech() / band.good.speech())
                * (band.good.floor / band.deaf.floor);
            let gate = ((ideal - GATE_OPEN) / (GATE_FULL - GATE_OPEN)).clamp(0.0, 1.0);
            let clean =
                (1.0 - OVERSUBTRACT * band.deaf.floor / band.deaf.power).clamp(0.0, 1.0);
            let target = if warming {
                0.0
            } else {
                gate * clean * ideal.min(GAIN_MAX)
            };

            let share = if target > band.gain { ATTACK } else { RELEASE };
            let step = share * (target - band.gain) / BLOCK as f32;
            for n in 0..BLOCK {
                band.gain += step;
                y[n] += band.sign * band.gain * deaf[n];
            }
        }
        for v in y.iter_mut() {
            *v = v.clamp(-1.0, 1.0);
        }
    }
}
// EVOLVE-BLOCK-END
