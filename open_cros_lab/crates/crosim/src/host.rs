//! Plays microphone signals through a built candidate.

use std::{
    io::{self, Read, Write},
    path::Path,
    process::{Child, Command, Stdio},
    thread,
    time::Duration,
};

use anyhow::Context;
use cros_abi::{BLOCK, MICS, Out};

use crate::{
    Failure,
    build::without_folders,
    device::Signals,
    feedback::{Feedback, Loop},
    process,
};

/// Far longer than a scene needs, even on a busy computer.
pub const TIMEOUT: Duration = Duration::from_secs(10);
const MAX_LOG_BYTES: u64 = 4 * 1024;

/// Returns what the candidate wants to add to the good ear, as long as the input.
///
/// The candidate runs in its own process and sees only these signals. With `feedback`,
/// each block also holds what the device itself played a little earlier.
pub fn play(
    host: &Path,
    mics: &Signals,
    feedback: Option<&Feedback>,
    timeout: Duration,
) -> Result<Vec<f32>, Failure> {
    let expected = blocks(mics) * BLOCK * 4;
    let output = match feedback {
        None => {
            let limit = expected as u64 + 1;
            feed("run", &mut Command::new(host), mics, limit, timeout)?.0
        }
        Some(feedback) => converse(host, mics, feedback, timeout)?,
    };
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
    samples.truncate(mics[0].len());
    Ok(samples)
}

/// Instructions executed on this computer, startup included. Needs Valgrind.
pub fn instructions(host: &Path, mics: &Signals, timeout: Duration) -> Result<u64, Failure> {
    let mut valgrind = Command::new("valgrind");
    valgrind
        .args(["--tool=cachegrind", "--cache-sim=no"])
        .arg("--cachegrind-out-file=/dev/null")
        .arg(host);
    let (_, log) = feed("compute", &mut valgrind, mics, 0, timeout)?;
    // ==1== I refs:        1,234,567
    let count = log
        .lines()
        .find_map(|line| line.split_once("I refs:"))
        .and_then(|(_, count)| count.trim().replace(',', "").parse().ok())
        .with_context(|| format!("no instruction count in: {log}"))?;
    Ok(count)
}

fn blocks(mics: &Signals) -> usize {
    assert!(mics.iter().all(|signal| signal.len() == mics[0].len()));
    mics[0].len().div_ceil(BLOCK)
}

/// One block as the candidate's process reads it, with something added to every
/// microphone.
fn block_bytes(mics: &Signals, block: usize, added: &[Out; MICS]) -> Vec<u8> {
    let start = block * BLOCK;
    mics.iter()
        .zip(added)
        .flat_map(|(signal, added)| {
            added.iter().enumerate().flat_map(move |(n, added)| {
                let room = signal.get(start + n).copied().unwrap_or(0.0);
                (room + added).clamp(-1.0, 1.0).to_le_bytes()
            })
        })
        .collect()
}

fn start(command: &mut Command) -> Result<Child, Failure> {
    let child = process::spawn(
        command
            .env_clear()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped()),
    )
    .with_context(|| format!("cannot start {}", command.get_program().display()))?;
    Ok(child)
}

/// Waits for a program and returns its log. Failing is a rejection by `gate`.
fn finish(gate: &str, mut child: Child, timeout: Duration) -> Result<String, Failure> {
    let log = process::drain(child.stderr.take().expect("stderr is piped"), MAX_LOG_BYTES);
    let status = process::wait(&mut child, timeout)?;
    let log = log.join().expect("reader does not panic")?;
    let log = String::from_utf8_lossy(&log).into_owned();
    match status {
        None => Err(Failure::rejected(
            gate,
            format!("did not finish in {timeout:?}"),
        )),
        Some(status) if !status.success() => {
            let log = without_folders(log.trim());
            Err(Failure::rejected(gate, format!("crashed: {log}")))
        }
        Some(_) => Ok(log),
    }
}

/// Runs a program on microphone signals. Returns up to `limit` bytes of its output, and
/// its log.
fn feed(
    gate: &str,
    command: &mut Command,
    mics: &Signals,
    limit: u64,
    timeout: Duration,
) -> Result<(Vec<u8>, String), Failure> {
    let nothing = [[0.0; BLOCK]; MICS];
    let input: Vec<u8> = (0..blocks(mics))
        .flat_map(|block| block_bytes(mics, block, &nothing))
        .collect();

    let mut child = start(command)?;
    let output = process::drain(child.stdout.take().expect("stdout is piped"), limit);
    let mut stdin = child.stdin.take().expect("stdin is piped");
    // If the candidate dies this fails, and the exit status says why.
    let writer = thread::spawn(move || stdin.write_all(&input));

    let finished = finish(gate, child, timeout);
    let output = output.join().expect("reader does not panic")?;
    let _ = writer.join().expect("writer does not panic");
    Ok((output, finished?))
}

/// Gives a candidate one block at a time, each with what came back of its earlier answers.
/// Returns its output.
fn converse(
    host: &Path,
    mics: &Signals,
    feedback: &Feedback,
    timeout: Duration,
) -> Result<Vec<u8>, Failure> {
    let mut child = start(Command::new(host).arg("answer-at-once"))?;
    let mut stdin = child.stdin.take().expect("stdin is piped");
    let mut stdout = child.stdout.take().expect("stdout is piped");
    thread::scope(|scope| {
        let talk = scope.spawn(move || -> io::Result<Vec<u8>> {
            let mut back = Loop::new(feedback);
            let mut output = Vec::new();
            for block in 0..blocks(mics) {
                stdin.write_all(&block_bytes(mics, block, &back.returning()))?;
                let mut bytes = [0; BLOCK * 4];
                stdout.read_exact(&mut bytes)?;
                output.extend(bytes);
                let (samples, _) = bytes.as_chunks();
                let mut samples = samples.iter().map(|&x| f32::from_le_bytes(x));
                back.play(&std::array::from_fn(|_| samples.next().expect("one block")));
            }
            Ok(output)
        });
        let finished = finish("run", child, timeout);
        let output = talk.join().expect("talker does not panic");
        finished?;
        Ok(output?)
    })
}
