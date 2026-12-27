//! The front right microphone, straight to the speaker: as loud at the ear as it is there.
use cros_abi::{Block, Out};

use crate::Unit;

pub struct Algorithm;

impl Algorithm {
    pub const fn new() -> Self {
        Self
    }

    pub fn play(&mut self, x: &Block, y: &mut Out) {
        *y = x.good;
    }

    pub fn think(&mut self, _: &mut impl Unit) -> bool {
        true
    }
}
