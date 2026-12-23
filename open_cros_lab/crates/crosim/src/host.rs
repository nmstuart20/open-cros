//! Plays microphone signals through a built candidate.

use std::{
    io::Write,
    path::Path,
    process::{Command, Stdio},
    thread,
    time::Duration,
};

use cros_abi::BLOCK;

use crate::{Failure, process};

/// Far longer than a scene needs, even on a busy computer.
pub const TIMEOUT: Duration = Duration::from_secs(10);
const MAX_LOG_BYTES: u64 = 4 * 1024;

/// Returns what the candidate wants to add to the good ear, as long as the input.
///
/// The candidate runs in its own process and sees only these two signals.
pub fn play(
    host: &Path,
    good: &[f32],
    deaf: &[f32],
    timeout: Duration,
) -> Result<Vec<f32>, Failure> {
    assert_eq!(good.len(), deaf.len());
    let blocks = good.len().div_ceil(BLOCK);

    let mut input = Vec::with_capacity(blocks * BLOCK * 8);
    for block in 0..blocks {
        for signal in [good, deaf] {
            for n in block * BLOCK..(block + 1) * BLOCK {
                let sample = signal.get(n).copied().unwrap_or(0.0);
                input.extend(sample.to_le_bytes());
            }
        }
    }

    let mut child = process::spawn(
        Command::new(host)
            .env_clear()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped()),
    )?;
    let expected = blocks * BLOCK * 4;
    let output = process::drain(
        child.stdout.take().expect("stdout is piped"),
        expected as u64 + 1,
    );
    let log = process::drain(child.stderr.take().expect("stderr is piped"), MAX_LOG_BYTES);
    let mut stdin = child.stdin.take().expect("stdin is piped");
    // If the candidate dies this fails, and the exit status below says why.
    let writer = thread::spawn(move || stdin.write_all(&input));

    let status = process::wait(&mut child, timeout)?;
    let output = output.join().expect("reader does not panic")?;
    let log = log.join().expect("reader does not panic")?;
    let _ = writer.join().expect("writer does not panic");

    match status {
        None => {
            return Err(Failure::rejected(
                "run",
                format!("did not finish in {timeout:?}"),
            ));
        }
        Some(status) if !status.success() => {
            let log = String::from_utf8_lossy(&log);
            return Err(Failure::rejected("run", format!("crashed: {}", log.trim())));
        }
        Some(_) if output.len() != expected => {
            return Err(Failure::rejected("run", "wrote the wrong amount of output"));
        }
        Some(_) => {}
    }

    let mut samples: Vec<f32> = output
        .as_chunks()
        .0
        .iter()
        .map(|&bytes| f32::from_le_bytes(bytes))
        .collect();
    // NaN is in no range, so this catches it too.
    if let Some(bad) = samples.iter().find(|y| !(-1.0..=1.0).contains(*y)) {
        return Err(Failure::rejected(
            "output",
            format!("output {bad} is outside -1.0 to 1.0"),
        ));
    }
    samples.truncate(good.len());
    Ok(samples)
}
