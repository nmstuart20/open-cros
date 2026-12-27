//! B6 exactly as the simulator runs it, all on the main processor.
use cros_abi::{Block, Out};

use crate::Unit;

#[allow(clippy::all)]
mod candidate {
    include!("../../../candidates/b6_network.rs");
}

pub struct Algorithm(candidate::Algo);

impl Algorithm {
    pub const fn new() -> Self {
        Self(candidate::Algo::new())
    }

    pub fn play(&mut self, x: &Block, y: &mut Out) {
        self.0.process(x, y);
    }

    pub fn think(&mut self, _: &mut impl Unit) -> bool {
        true
    }
}
