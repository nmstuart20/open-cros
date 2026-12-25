//! Checks the default candidate. Expected to fail if `CROS_CANDIDATE` is set.

use cros_abi::{BLOCK, Block};
use cros_candidate::Algo;

#[test]
fn passes_the_deaf_side_through_and_ignores_the_rest() {
    let deaf = core::array::from_fn(|n| n as f32 / BLOCK as f32 - 0.5);
    let mut out = [9.0; BLOCK];
    Algo::new().process(
        &Block::new([[0.7; BLOCK], deaf, [0.6; BLOCK], [0.5; BLOCK], [0.4; BLOCK]]),
        &mut out,
    );
    assert_eq!(out, deaf);
}
