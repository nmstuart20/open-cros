//! Runs one candidate over one scene, from stdin to stdout.
//!
//! Reads blocks of samples, one microphone after another in the order of `Block`, and
//! writes the block to add to the good ear, all little-endian f32. Ends with the input. A
//! new process per scene means a new `Algo` per scene.
//!
//! With any argument, each block is answered at once, so that what the candidate plays can
//! be part of what it hears next.

use std::{
    env,
    io::{self, BufReader, BufWriter, ErrorKind, Read, Write},
    sync::Mutex,
    thread,
};

use cros_abi::{BLOCK, Block, MICS};
use cros_candidate::Algo;

/// The limit in SPEC §6.2 plus an equal allowance for this loop and for pointers
/// twice as wide as the target's. Overflow ends the process. This is a coarse
/// check: the real one needs the target.
const STACK_BYTES: usize = 2 * 16 * 1024;

/// Built at compile time, as in firmware, so that it never passes over the stack.
static ALGO: Mutex<Algo> = Mutex::new(Algo::new());

fn main() -> io::Result<()> {
    thread::Builder::new()
        .stack_size(STACK_BYTES)
        .spawn(run)?
        .join()
        .expect("a panic aborts")
}

fn run() -> io::Result<()> {
    let mut algo = ALGO.lock().expect("a panic aborts");
    let mut input = BufReader::new(io::stdin());
    let mut output = BufWriter::new(io::stdout());
    let mut bytes = [0; MICS * BLOCK * 4];
    let answer_at_once = env::args_os().len() > 1;

    loop {
        match input.read_exact(&mut bytes) {
            Err(e) if e.kind() == ErrorKind::UnexpectedEof => return output.flush(),
            result => result?,
        }
        let sample = |n: usize| {
            f32::from_le_bytes([
                bytes[4 * n],
                bytes[4 * n + 1],
                bytes[4 * n + 2],
                bytes[4 * n + 3],
            ])
        };
        let microphone = |m: usize| std::array::from_fn(|n| sample(m * BLOCK + n));
        let x = Block::new(std::array::from_fn(microphone));
        let mut y = [0.0; BLOCK];
        algo.process(&x, &mut y);
        for sample in y {
            output.write_all(&sample.to_le_bytes())?;
        }
        if answer_at_once {
            output.flush()?;
        }
    }
}
