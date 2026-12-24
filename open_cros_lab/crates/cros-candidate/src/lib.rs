//! Compiles exactly one candidate file and checks that it fits the contract.
//!
//! `CROS_CANDIDATE` selects the file, defaulting to plain CROS, and `CROS_WEIGHTS` its
//! weights file, defaulting to none. Use absolute paths. Nothing here vets the source: run untrusted code through `crosim gate`.
#![no_std]
#![forbid(unsafe_code)]

// Candidates are judged by score, not style.
#[allow(clippy::all)]
mod candidate {
    include!(concat!(env!("OUT_DIR"), "/candidate.rs"));
}

pub use candidate::Algo;

/// The candidate's weights file, for it to use as `crate::WEIGHTS`. Counts as a constant
/// table.
pub const WEIGHTS: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/candidate.weights"));

use cros_abi::{Block, MAX_STATE_BYTES, Out};

const _: () = {
    let _: fn(&mut Algo, &Block, &mut Out) = Algo::process;
    let _ = Algo::new();
    assert!(
        size_of::<Algo>() <= MAX_STATE_BYTES,
        "Algo state is larger than 64 KiB"
    );
};
