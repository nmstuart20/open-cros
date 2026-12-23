// EVOLVE-BLOCK-START
use cros_abi::{Block, Out, BLOCK};

pub struct Algo {
    gain: f32,
}

impl Algo {
    pub const fn new() -> Self {
        Self { gain: 1.0 }
    }

    pub fn process(&mut self, x: &Block, y: &mut Out) {
        for n in 0..BLOCK {
            y[n] = self.gain * x.deaf[n];
        }
    }
}
// EVOLVE-BLOCK-END
