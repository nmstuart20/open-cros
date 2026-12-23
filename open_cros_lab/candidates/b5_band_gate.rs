// EVOLVE-BLOCK-START
// B3 in separate frequency bands, because the head blocks high frequencies more.
use cros_abi::{BLOCK, Block, Out};
use cros_dsp::{Biquad, NoiseFloor, Smoother};

const BANDS: usize = 4;
/// Edges between bands, from the highest down.
const EDGES_HZ: [f32; BANDS - 1] = [3000.0, 1500.0, 700.0];

/// Deaf-side noise relative to good-side noise, in each band. Fully open below the
/// first level and fully turned down above the second.
const OPEN_DB: f32 = 0.0;
const CLOSED_DB: f32 = 3.0;

const OPEN_GAIN: f32 = 1.0;
const CLOSED_GAIN: f32 = 0.1;

const FLOOR_RISE_DB_PER_S: f32 = 5.0;
const GAIN_SMOOTHING_MS: f32 = 50.0;

/// Splits sound into bands that add back up to exactly the input, without delay.
struct Split {
    low_pass: [Biquad; BANDS - 1],
}

impl Split {
    const fn new() -> Self {
        Self {
            low_pass: [
                Biquad::low_pass(EDGES_HZ[0]),
                Biquad::low_pass(EDGES_HZ[1]),
                Biquad::low_pass(EDGES_HZ[2]),
            ],
        }
    }

    fn process(&mut self, x: &[f32; BLOCK]) -> [[f32; BLOCK]; BANDS] {
        let mut bands = [[0.0; BLOCK]; BANDS];
        for n in 0..BLOCK {
            let mut rest = x[n];
            for (band, low_pass) in self.low_pass.iter_mut().enumerate() {
                let low = low_pass.process(rest);
                bands[band][n] = rest - low;
                rest = low;
            }
            bands[BANDS - 1][n] = rest;
        }
        bands
    }
}

pub struct Algo {
    good: Split,
    deaf: Split,
    good_floor: [NoiseFloor; BANDS],
    deaf_floor: [NoiseFloor; BANDS],
    gain: [Smoother; BANDS],
}

impl Algo {
    pub const fn new() -> Self {
        Self {
            good: Split::new(),
            deaf: Split::new(),
            good_floor: [NoiseFloor::new(FLOOR_RISE_DB_PER_S); BANDS],
            deaf_floor: [NoiseFloor::new(FLOOR_RISE_DB_PER_S); BANDS],
            gain: [Smoother::new(GAIN_SMOOTHING_MS * 16.0, OPEN_GAIN); BANDS],
        }
    }

    pub fn process(&mut self, x: &Block, y: &mut Out) {
        let good = self.good.process(&x.good);
        let deaf = self.deaf.process(&x.deaf);
        y.fill(0.0);
        for band in 0..BANDS {
            let excess_db = self.deaf_floor[band].process(&deaf[band])
                - self.good_floor[band].process(&good[band]);
            let closed = ((excess_db - OPEN_DB) / (CLOSED_DB - OPEN_DB)).clamp(0.0, 1.0);
            let target = OPEN_GAIN + closed * (CLOSED_GAIN - OPEN_GAIN);
            for n in 0..BLOCK {
                y[n] += self.gain[band].process(target) * deaf[band][n];
            }
        }
        for y in y.iter_mut() {
            *y = y.clamp(-1.0, 1.0);
        }
    }
}
// EVOLVE-BLOCK-END
