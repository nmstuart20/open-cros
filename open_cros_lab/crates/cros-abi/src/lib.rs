//! The contract between a candidate algorithm and whatever hosts it (SPEC §6).
//!
//! Changing anything here changes what every stored score means.
#![no_std]
#![forbid(unsafe_code)]

/// Sample rate in Hz.
pub const FS: usize = 16_000;

/// Samples per block: 1 ms.
pub const BLOCK: usize = 16;

/// Upper bound on `size_of::<Algo>()`.
pub const MAX_STATE_BYTES: usize = 64 * 1024;

/// Upper bound on constant tables, as linked for the target.
pub const MAX_TABLE_BYTES: usize = 1088 * 1024;

/// Most delay the algorithm may add: 2 ms.
pub const MAX_DELAY: usize = 32;

/// Sound to add to the good ear, within ±1.0 full scale.
pub type Out = [f32; BLOCK];

/// How many microphones a `Block` holds.
pub const MICS: usize = 5;

/// One block of input from every microphone. "Good" is the side of the hearing ear, where
/// the speaker is.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Block {
    /// Just behind the hinge.
    pub good: [f32; BLOCK],
    pub deaf: [f32; BLOCK],
    /// On the same arms, 31 mm further back. `good_rear` is the closest to the speaker.
    pub good_rear: [f32; BLOCK],
    pub deaf_rear: [f32; BLOCK],
    /// Above the nose, facing forward.
    pub center: [f32; BLOCK],
}

impl Block {
    /// From one array for each microphone, in the order of the fields.
    pub const fn new([good, deaf, good_rear, deaf_rear, center]: [[f32; BLOCK]; MICS]) -> Self {
        Self {
            good,
            deaf,
            good_rear,
            deaf_rear,
            center,
        }
    }
}
