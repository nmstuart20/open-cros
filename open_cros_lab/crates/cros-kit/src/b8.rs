//! B8, split between the main processor and a neural unit. The candidate's own file is
//! included here, so that its parts can be called one by one.
// Its `process` is only used by the test.
#![allow(clippy::all, dead_code)]
include!("../../../candidates/b8_network.rs");

use crate::{GAINS, Unit};

const _: () = assert!(FEATURES == crate::FEATURES && MICS * BANDS == GAINS);

/// Does the same as `Algo::process`, with the same delay, but every block first plays and
/// then thinks. Of the four blocks of a hop, the first listens and starts the unit, the
/// second leaves it time, and the last two share the work of making the filters.
pub struct Algorithm {
    algo: Algo,
    /// What `play` needs of the microphones. Those in `algo` are for listening, and get
    /// the newest block only after that.
    recent: [History<{ BEAM_TAPS + BLOCK }>; MICS],
    newest: [[f32; BLOCK]; MICS],
    gains: [f32; GAINS],
}

impl Algorithm {
    pub const fn new() -> Self {
        Self {
            algo: Algo::new(),
            recent: [History([0.0; BEAM_TAPS + BLOCK]); MICS],
            newest: [[0.0; BLOCK]; MICS],
            gains: [0.0; GAINS],
        }
    }

    /// Works on all samples of a block at once, which takes the kit less time than one by
    /// one. That only changes the rounding.
    pub fn play(&mut self, x: &Block, y: &mut Out) {
        self.newest = [x.good, x.deaf, x.good_rear, x.deaf_rear, x.center];
        for (mic, newest) in self.recent.iter_mut().zip(&self.newest) {
            mic.push(newest);
        }
        let algo = &mut self.algo;
        let (mut old, mut new) = ([0.0; BLOCK], [0.0; BLOCK]);
        for (beam, filters) in BEAMS.iter().enumerate() {
            let mut mixed = [0.0; BLOCK];
            for (mic, filter) in self.recent.iter().zip(filters) {
                add_filtered(&mic.0, filter, &mut mixed);
            }
            let sound = &mut algo.beams[beam];
            sound.push(&mixed);
            add_filtered(&sound.0, &algo.old[beam], &mut old);
            add_filtered(&sound.0, &algo.new[beam], &mut new);
        }
        for (n, share) in SHARES[algo.phase].into_iter().enumerate() {
            y[n] = (old[n] * (1.0 - share) + new[n] * share).clamp(-1.0, 1.0);
        }
    }

    /// False if the unit failed.
    pub fn think(&mut self, unit: &mut impl Unit) -> bool {
        let algo = &mut self.algo;
        let mut worked = true;
        match algo.phase {
            0 => {
                algo.listen();
                worked = unit.start(&algo.features);
            }
            2 => {
                worked = unit.finish(&mut self.gains);
                for gain in &mut self.gains {
                    let db = LEAST_DB + (MOST_DB - LEAST_DB) * *gain;
                    *gain = db * (core::f32::consts::LN_10 / 20.0);
                }
                algo.filters_for(&self.gains, 0, 1);
                algo.begin_filters(&self.gains, 2, 3);
            }
            3 => {
                algo.finish_filters(2, 3);
                algo.filters_for(&self.gains, 4, 4);
                algo.old = algo.new;
                algo.new = algo.next;
            }
            _ => {}
        }
        for (mic, newest) in algo.mics.iter_mut().zip(&self.newest) {
            mic.push(newest);
        }
        algo.phase = (algo.phase + 1) % PHASES;
        worked
    }
}

/// How far each sample of a hop is from the old filters to the new ones. Ready-made, because
/// Rust 1.99.1 got the conversion wrong here for the kit (`firmware/check_rust.sh`).
const SHARES: [[f32; BLOCK]; PHASES] = {
    let mut shares = [[0.0; BLOCK]; PHASES];
    let mut n = 0;
    while n < HOP {
        shares[n / BLOCK][n % BLOCK] = (n + 1) as f32 / HOP as f32;
        n += 1;
    }
    shares
};

/// Adds the newest block of `sound`, through a filter whose last tap is for the newest
/// sample.
#[inline(never)]
fn add_filtered(sound: &[f32], taps: &[f32], y: &mut Out) {
    let from = &sound[sound.len() - BLOCK + 1 - taps.len()..];
    let mut sums = *y;
    for (x, &tap) in from.array_windows::<BLOCK>().zip(taps) {
        for n in 0..BLOCK {
            sums[n] += x[n] * tap;
        }
    }
    *y = sums;
}

/// The candidate's own network, in place of a neural unit.
pub struct SoftwareUnit {
    network: Algo,
    gains: [f32; GAINS],
}

impl SoftwareUnit {
    pub const fn new() -> Self {
        Self {
            network: Algo::new(),
            gains: [0.0; GAINS],
        }
    }
}

impl Unit for SoftwareUnit {
    fn start(&mut self, features: &[f32; FEATURES]) -> bool {
        let network = &mut self.network;
        ENTER.apply(features, &mut network.entered);
        for x in &mut network.entered {
            *x = x.max(0.0);
        }
        FROM_INPUT.apply(&network.entered, &mut network.from_input);
        FROM_MEMORY.apply(&network.memory, &mut network.from_memory);
        network.remember();
        LEAVE.apply(&network.memory, &mut self.gains);
        self.gains = self.gains.map(sigmoid);
        true
    }

    fn finish(&mut self, gains: &mut [f32; GAINS]) -> bool {
        *gains = self.gains;
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn split_and_whole_sound_the_same() {
        let (mut whole, mut split) = (Algo::new(), Algorithm::new());
        let mut unit = SoftwareUnit::new();
        let mut seed = 1u32;
        let (mut loudest, mut error) = (0.0f32, 0.0f32);
        for block in 0..400 {
            let x = Block::new(core::array::from_fn(|_| {
                core::array::from_fn(|_| {
                    seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                    // Comes and goes, so that the gains change.
                    let level = if block / 60 % 2 == 0 { 0.02 } else { 0.0005 };
                    (seed as i32 as f32 / i32::MAX as f32) * level
                })
            }));
            let (mut a, mut b) = ([0.0; BLOCK], [0.0; BLOCK]);
            whole.process(&x, &mut a);
            split.play(&x, &mut b);
            assert!(split.think(&mut unit));
            for (a, b) in a.iter().zip(&b) {
                loudest = loudest.max(a.abs());
                error = error.max((a - b).abs());
            }
        }
        assert!(loudest > 1e-4, "it was silent");
        assert!(error < 1e-5 * loudest, "{error} of {loudest}");
    }
}
