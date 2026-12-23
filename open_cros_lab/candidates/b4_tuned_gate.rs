// EVOLVE-BLOCK-START
// CROS that turns itself down when the deaf side is the noisier one.
use cros_abi::{BLOCK, Block, Out};
use cros_dsp::{NoiseFloor, Smoother};

/// Deaf-side noise relative to good-side noise. Fully open below the first level and
/// fully turned down above the second.
const OPEN_DB: f32 = 4.25;
const CLOSED_DB: f32 = 12.0;

const OPEN_GAIN: f32 = 0.0;
const CLOSED_GAIN: f32 = 0.72;

const FLOOR_RISE_DB_PER_S: f32 = 39.223;
const GAIN_SMOOTHING_MS: f32 = 496.495;

pub struct Algo {
    good_floor: NoiseFloor,
    deaf_floor: NoiseFloor,
    gain: Smoother,
}

impl Algo {
    pub const fn new() -> Self {
        Self {
            good_floor: NoiseFloor::new(FLOOR_RISE_DB_PER_S),
            deaf_floor: NoiseFloor::new(FLOOR_RISE_DB_PER_S),
            gain: Smoother::new(GAIN_SMOOTHING_MS * 16.0, OPEN_GAIN),
        }
    }

    pub fn process(&mut self, x: &Block, y: &mut Out) {
        let excess_db = self.deaf_floor.process(&x.deaf) - self.good_floor.process(&x.good);
        let closed = ((excess_db - OPEN_DB) / (CLOSED_DB - OPEN_DB)).clamp(0.0, 1.0);
        let target = OPEN_GAIN + closed * (CLOSED_GAIN - OPEN_GAIN);
        for n in 0..BLOCK {
            y[n] = (self.gain.process(target) * x.deaf[n]).clamp(-1.0, 1.0);
        }
    }
}
// EVOLVE-BLOCK-END
