//! Plays microphone signals through a built candidate.

use std::{
    io::Write,
    path::Path,
    process::{Command, Stdio},
    thread,
    time::Duration,
};

use anyhow::Context;
use cros_abi::BLOCK;

use crate::{Failure, build::without_folders, process};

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
    let expected = good.len().div_ceil(BLOCK) * BLOCK * 4;
    let limit = expected as u64 + 1;
    let (output, _) = feed("run", &mut Command::new(host), good, deaf, limit, timeout)?;
    if output.len() != expected {
        return Err(Failure::rejected("run", "wrote the wrong amount of output"));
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

/// Instructions executed on this computer, startup included. Needs Valgrind.
pub fn instructions(
    host: &Path,
    good: &[f32],
    deaf: &[f32],
    timeout: Duration,
) -> Result<u64, Failure> {
    let mut valgrind = Command::new("valgrind");
    valgrind
        .args(["--tool=cachegrind", "--cache-sim=no"])
        .arg("--cachegrind-out-file=/dev/null")
        .arg(host);
    let (_, log) = feed("compute", &mut valgrind, good, deaf, 0, timeout)?;
    // ==1== I refs:        1,234,567
    let count = log
        .lines()
        .find_map(|line| line.split_once("I refs:"))
        .and_then(|(_, count)| count.trim().replace(',', "").parse().ok())
        .with_context(|| format!("no instruction count in: {log}"))?;
    Ok(count)
}

/// Runs a program on microphone signals. Returns up to `limit` bytes of its output, and
/// its log. Failing is a rejection by `gate`.
fn feed(
    gate: &str,
    command: &mut Command,
    good: &[f32],
    deaf: &[f32],
    limit: u64,
    timeout: Duration,
) -> Result<(Vec<u8>, String), Failure> {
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
        command
            .env_clear()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped()),
    )
    .with_context(|| format!("cannot start {}", command.get_program().display()))?;
    let output = process::drain(child.stdout.take().expect("stdout is piped"), limit);
    let log = process::drain(child.stderr.take().expect("stderr is piped"), MAX_LOG_BYTES);
    let mut stdin = child.stdin.take().expect("stdin is piped");
    // If the candidate dies this fails, and the exit status below says why.
    let writer = thread::spawn(move || stdin.write_all(&input));

    let status = process::wait(&mut child, timeout)?;
    let output = output.join().expect("reader does not panic")?;
    let log = log.join().expect("reader does not panic")?;
    let log = String::from_utf8_lossy(&log).into_owned();
    let _ = writer.join().expect("writer does not panic");

    match status {
        None => Err(Failure::rejected(
            gate,
            format!("did not finish in {timeout:?}"),
        )),
        Some(status) if !status.success() => {
            let log = without_folders(log.trim());
            Err(Failure::rejected(gate, format!("crashed: {log}")))
        }
        Some(_) => Ok((output, log)),
    }
}
