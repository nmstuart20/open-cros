//! What the kit does with sound, apart from the hardware (SPEC §6.6): from the microphones
//! through the algorithm and the limiter to the speaker, and when to be silent.
//!
//! `play.rs` runs it on a computer, and `firmware/` on the kit.
#![no_std]
#![deny(unsafe_code)]

#[cfg(target_os = "none")]
mod ffi;
mod output;

pub use output::{CEILING_PA, LOUDEST_PA, Limiter, Output};

use cros_abi::{BLOCK, Block, FS, MICS};

/// Matches the simulator: this many pascals at a microphone are 1.0 for the algorithm.
pub const FULL_SCALE_PA: f32 = 20.0;

/// The largest number that a microphone gives, in pascals. **Assumed, not measured:** it
/// takes the pressure that a full-scale sine of 120 dB SPL has.
pub const MIC_FULL_SCALE_PA: f32 = 28.28;

/// Corrects each microphone's level in dB, in the order of `Block`. **Not measured yet.**
pub const MIC_CORRECTION_DB: [f32; MICS] = [0.0; MICS];

/// Inputs and outputs of the network that a neural unit works out.
pub const FEATURES: usize = 624;
pub const GAINS: usize = 240;

/// Works out one step of B8's network while the main processor goes on. Its memory from
/// one step to the next stays inside.
pub trait Unit {
    /// Both say whether it worked. If not, the kit goes silent.
    fn start(&mut self, features: &[f32; FEATURES]) -> bool;
    /// At least 1 ms after `start`. Gains are from 0 to 1.
    fn finish(&mut self, gains: &mut [f32; GAINS]) -> bool;
}

/// For algorithms that use none.
pub struct NoUnit;

impl Unit for NoUnit {
    fn start(&mut self, _: &[f32; FEATURES]) -> bool {
        false
    }

    fn finish(&mut self, _: &mut [f32; GAINS]) -> bool {
        false
    }
}

#[cfg(all(feature = "b8", not(feature = "software-unit")))]
pub const WEIGHTS: &[u8] = include_bytes!("../../../candidates/b8_network.weights");
/// The emulated board has too little of its first memory for them.
#[cfg(all(feature = "b8", feature = "software-unit"))]
pub const WEIGHTS: &[u8] = {
    const FILE: &[u8] = include_bytes!("../../../candidates/b8_network.weights");
    #[cfg_attr(
        target_os = "none",
        allow(unsafe_code),
        unsafe(link_section = ".weights")
    )]
    static BYTES: [u8; FILE.len()] = *FILE.first_chunk().unwrap();
    &BYTES
};
#[cfg(feature = "b8")]
#[path = "b8.rs"]
mod algorithm;

#[cfg(all(feature = "b6", not(feature = "b8")))]
pub const WEIGHTS: &[u8] = include_bytes!("../../../candidates/b6_network.weights");
#[cfg(all(feature = "b6", not(feature = "b8")))]
#[path = "b6.rs"]
mod algorithm;

#[cfg(not(any(feature = "b6", feature = "b8")))]
#[path = "through.rs"]
mod algorithm;

use algorithm::Algorithm;
#[cfg(feature = "b8")]
pub use algorithm::SoftwareUnit;

/// From one microphone sample of each kind, in the order of `Block`.
pub type Heard = [[i16; MICS]; BLOCK];
/// For the converter: 24 bits, the same for left and right.
pub type Played = [[i32; 2]; BLOCK];

pub struct Kit {
    algorithm: Algorithm,
    output: Output,
    scales: [f32; MICS],
    /// Sums of squares since the last look, in units of full scale.
    energy: [f32; MICS],
    samples: usize,
}

impl Kit {
    pub const fn new() -> Self {
        Self {
            algorithm: Algorithm::new(),
            output: Output::new(),
            scales: [0.0; MICS],
            energy: [0.0; MICS],
            samples: 0,
        }
    }

    /// Call this once before the first block.
    pub fn prepare(&mut self) {
        self.scales = MIC_CORRECTION_DB
            .map(|db| MIC_FULL_SCALE_PA / FULL_SCALE_PA / 32768.0 * libm::powf(10.0, db / 20.0));
    }

    /// The wearer pressed the button: sound on, or off again.
    pub fn press(&mut self) {
        self.output.press();
    }

    /// Something went wrong. Silent from here on, until the next press.
    pub fn fault(&mut self) {
        self.output.fault();
    }

    pub fn is_on(&self) -> bool {
        self.output.is_on()
    }

    /// One millisecond, from the microphones to the speaker. This part has to be quick.
    /// False if the algorithm failed.
    pub fn play(&mut self, heard: &Heard, played: &mut Played) -> bool {
        let mut mics = [[0.0; BLOCK]; MICS];
        for (n, heard) in heard.iter().enumerate() {
            for (mic, &x) in heard.iter().enumerate() {
                mics[mic][n] = (f32::from(x) * self.scales[mic]).clamp(-1.0, 1.0);
            }
        }
        for (energy, mic) in self.energy.iter_mut().zip(&mics) {
            *energy += mic.iter().map(|x| x * x).sum::<f32>();
        }
        self.samples += BLOCK;

        let mut y = [0.0; BLOCK];
        self.algorithm.play(&Block::new(mics), &mut y);
        let worked = y.iter().all(|y| y.is_finite());
        if !worked {
            self.fault();
        }
        self.output.play(&y, played);
        worked
    }

    /// Call this after every `play`, once the sound is on its way. It may take longer than
    /// a millisecond, but not on average. False if the neural unit failed.
    pub fn think(&mut self, unit: &mut impl Unit) -> bool {
        let worked = self.algorithm.think(unit);
        if !worked {
            self.fault();
        }
        worked
    }

    /// Each microphone's level since the last call, in dB SPL. Only as right as
    /// `MIC_FULL_SCALE_PA`.
    pub fn levels(&mut self) -> [f32; MICS] {
        let samples = self.samples.max(1) as f32;
        self.samples = 0;
        core::mem::replace(&mut self.energy, [0.0; MICS]).map(|energy| {
            let pressure = libm::sqrtf(energy / samples) * FULL_SCALE_PA;
            20.0 * libm::log10f(pressure.max(1e-9) / 20e-6)
        })
    }
}

impl Default for Kit {
    fn default() -> Self {
        Self::new()
    }
}

/// How many samples `ms` milliseconds take.
const fn samples(ms: usize) -> usize {
    ms * FS / 1000
}
