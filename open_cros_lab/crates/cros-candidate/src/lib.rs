//! Compiles exactly one candidate file and checks that it fits the contract.
//!
//! `CROS_CANDIDATE` selects the file, defaulting to plain CROS. Use an absolute
//! path. Nothing here vets the source: run untrusted code through `crosim gate`.
#![no_std]
#![forbid(unsafe_code)]

// Candidates are judged by score, not style.
#[allow(clippy::all)]
mod candidate {
    include!(concat!(env!("OUT_DIR"), "/candidate.rs"));
}

pub use candidate::Algo;

use cros_abi::{Block, MAX_STATE_BYTES, Out};

const _: () = {
    let _: fn(&mut Algo, &Block, &mut Out) = Algo::process;
    let _ = Algo::new();
    assert!(
        size_of::<Algo>() <= MAX_STATE_BYTES,
        "Algo state is larger than 64 KiB"
    );
};
