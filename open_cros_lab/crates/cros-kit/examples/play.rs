//! Plays a recording through the kit's program on this computer, to compare the kit with.
//!
//!     cargo run --release -p cros-kit --example play --features b8 -- in.raw out.raw
//!
//! In: 16-bit whole numbers at 16 kHz, one from each microphone in turn. Out: 32-bit whole
//! numbers, left and right. The button is pressed at the start.
use std::{env, error::Error, fs};

use cros_kit::Kit;

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<String> = env::args().skip(1).collect();
    let [from, to] = &args[..] else {
        return Err("usage: play in.raw out.raw".into());
    };
    #[cfg(feature = "b8")]
    let mut unit = cros_kit::SoftwareUnit::new();
    #[cfg(not(feature = "b8"))]
    let mut unit = cros_kit::NoUnit;
    let mut kit = Box::new(Kit::new());
    kit.prepare();
    kit.press();

    let heard: Vec<i16> = fs::read(from)?
        .as_chunks::<2>()
        .0
        .iter()
        .map(|&x| i16::from_le_bytes(x))
        .collect();
    let mut out = Vec::new();
    for block in heard.as_chunks::<5>().0.as_chunks::<16>().0 {
        let mut played = [[0; 2]; 16];
        if !kit.play(block, &mut played) || !kit.think(&mut unit) {
            return Err("the algorithm failed".into());
        }
        out.extend(played.iter().flatten().flat_map(|x| x.to_le_bytes()));
    }
    Ok(fs::write(to, out)?)
}
