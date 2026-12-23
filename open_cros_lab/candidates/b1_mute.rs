// EVOLVE-BLOCK-START
use cros_abi::{Block, Out};

pub struct Algo;

impl Algo {
    pub const fn new() -> Self {
        Self
    }

    pub fn process(&mut self, _x: &Block, y: &mut Out) {
        y.fill(0.0);
    }
}
// EVOLVE-BLOCK-END
