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

/// One block of input from both microphones.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Block {
    pub good: [f32; BLOCK],
    pub deaf: [f32; BLOCK],
}
