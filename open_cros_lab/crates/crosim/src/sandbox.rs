//! Builds and runs one candidate in a container (SPEC §10.1).
//!
//! `crosim worker` runs inside, as the only thing the container starts. It receives the
//! source and then microphone signals over a pipe, and answers with what the candidate
//! wants to play. Linting, scenes, clean stems and scores all stay outside.

use std::{
    collections::HashMap,
    io::{self, BufReader, BufWriter, Read, Write},
    process::{Child, ChildStdin, Command, Stdio},
    sync::{
        Arc, Mutex, PoisonError,
        atomic::{AtomicU64, Ordering},
        mpsc,
    },
    thread,
    time::Duration,
};

use anyhow::{Context, Result, anyhow, bail, ensure};
use serde::{Deserialize, Serialize, de::DeserializeOwned};

use crate::{
    Failure,
    build::{Built, Sizes, build},
    catalog::sha256_hex,
    device::Signals,
    feedback::Feedback,
    host::{self, TIMEOUT},
    process,
    program::Program,
};

pub const IMAGE: &str = "localhost/open-cros-lab-sandbox";
const REBUILD: &str = "podman build -t open-cros-lab-sandbox . (in open_cros_lab)";

/// A whole candidate, every scene included. Podman ends the container after this even if
/// `crosim` is gone.
const LIFETIME: Duration = Duration::from_secs(600);
const MAX_LOG_BYTES: u64 = 16 * 1024;
/// Far more than one scene, and little enough to refuse nonsense before allocating.
const MAX_FRAME_BYTES: u32 = 64 * 1024 * 1024;

/// Everything that decides what a candidate is built into and how it is run. The image
/// holds a copy, so a stale image must be noticed.
fn fingerprint() -> String {
    const FILES: &[&[u8]] = &[
        include_bytes!("../../../Cargo.lock"),
        include_bytes!("../../../Cargo.toml"),
        include_bytes!("../../../rust-toolchain.toml"),
        include_bytes!("../../cros-abi/src/lib.rs"),
        include_bytes!("../../cros-dsp/src/lib.rs"),
        include_bytes!("../../cros-candidate/Cargo.toml"),
        include_bytes!("../../cros-candidate/build.rs"),
        include_bytes!("../../cros-candidate/src/lib.rs"),
        include_bytes!("../../cros-candidate/src/bin/host.rs"),
        include_bytes!("../../cros-candidate/src/bin/image.rs"),
        include_bytes!("build.rs"),
        include_bytes!("device.rs"),
        include_bytes!("feedback.rs"),
        include_bytes!("host.rs"),
        include_bytes!("process.rs"),
        include_bytes!("program.rs"),
        include_bytes!("sandbox.rs"),
    ];
    let hashes: Vec<String> = FILES.iter().map(|file| sha256_hex(file)).collect();
    sha256_hex(hashes.concat().as_bytes())
}

#[derive(Serialize, Deserialize)]
struct Hello {
    fingerprint: String,
}

/// Followed by one frame of weights.
#[derive(Serialize, Deserialize)]
struct BuildRequest {
    source: String,
    timeout: Duration,
}

#[derive(Serialize, Deserialize)]
struct Request {
    id: u64,
    work: Work,
}

/// Each is followed by one frame of audio for each microphone.
#[derive(Clone, Serialize, Deserialize)]
enum Work {
    Play { feedback: Option<Feedback> },
    Count,
}

#[derive(Serialize, Deserialize)]
struct Reply {
    id: u64,
    outcome: Outcome<Done>,
}

#[derive(Serialize, Deserialize)]
enum Done {
    /// Followed by one frame of audio.
    Played,
    Counted(u64),
}

#[derive(Serialize, Deserialize)]
enum Outcome<T> {
    Ok(T),
    Rejected { gate: String, detail: String },
    Tool(String),
}

impl<T> From<Result<T, Failure>> for Outcome<T> {
    fn from(result: Result<T, Failure>) -> Self {
        match result {
            Ok(done) => Self::Ok(done),
            Err(Failure::Rejected { gate, detail }) => Self::Rejected { gate, detail },
            Err(Failure::Tool(e)) => Self::Tool(format!("{e:#}")),
        }
    }
}

impl<T> From<Outcome<T>> for Result<T, Failure> {
    fn from(outcome: Outcome<T>) -> Self {
        match outcome {
            Outcome::Ok(done) => Ok(done),
            Outcome::Rejected { gate, detail } => Err(Failure::Rejected { gate, detail }),
            Outcome::Tool(message) => Err(Failure::Tool(anyhow!("in the sandbox: {message}"))),
        }
    }
}

type Answer = (Outcome<Done>, Vec<f32>);
/// Who waits for which reply. `None` once the container is gone.
type Waiting = Mutex<Option<HashMap<u64, mpsc::Sender<Answer>>>>;

/// `podman run` with every restriction, up to the name of the image.
pub fn container() -> Command {
    let mut podman = Command::new("podman");
    podman
        .args(["run", "--rm", "--interactive", "--pull=never"])
        .args(["--network=none", "--read-only", "--read-only-tmpfs=false"])
        .args(["--tmpfs=/tmp:rw,exec,nosuid,nodev,size=512m"])
        .args(["--cap-drop=all", "--security-opt=no-new-privileges"])
        .args(["--memory=1536m", "--memory-swap=1536m"])
        .args(["--pids-limit=256", "--cpus=4"])
        .arg(format!("--timeout={}", LIFETIME.as_secs()));
    podman
}

/// A container holding one built candidate. Removed on drop.
pub struct Sandbox {
    child: Child,
    /// `None` only while dropping.
    requests: Option<Mutex<BufWriter<ChildStdin>>>,
    waiting: Arc<Waiting>,
    next_id: AtomicU64,
    pub sizes: Sizes,
}

impl Sandbox {
    /// Starts a container and builds the candidate in it. Lint first. `timeout` applies
    /// to each of the two builds.
    pub fn start(program: &Program, timeout: Duration) -> Result<Self, Failure> {
        let mut child = process::spawn(
            container()
                .arg(IMAGE)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped()),
        )
        .context("cannot start podman")?;
        let log = process::drain(child.stderr.take().expect("stderr is piped"), MAX_LOG_BYTES);
        let mut replies = BufReader::new(child.stdout.take().expect("stdout is piped"));
        let mut requests = BufWriter::new(child.stdin.take().expect("stdin is piped"));

        let mut build = || -> Result<Outcome<Sizes>> {
            let hello: Hello = read_json(&mut replies)?;
            ensure!(
                hello.fingerprint == fingerprint(),
                "the sandbox image is out of date; run {REBUILD}"
            );
            let source = program.source.clone();
            write_json(&mut requests, &BuildRequest { source, timeout })?;
            write_frame(&mut requests, &program.weights)?;
            requests.flush()?;
            read_json(&mut replies)
        };
        let sizes = match build() {
            Ok(outcome) => Result::from(outcome),
            Err(e) => {
                // It has said all it will: end it, so that its log ends too.
                let _ = child.kill();
                let log = log.join().expect("reader does not panic")?;
                let log = String::from_utf8_lossy(&log);
                Err(Failure::Tool(e.context(format!(
                    "the sandbox did not start; if its image is missing, run {REBUILD}\n{}",
                    log.trim()
                ))))
            }
        };
        let sizes = match sizes {
            Ok(sizes) => sizes,
            Err(failure) => {
                drop(requests);
                let _ = child.wait();
                return Err(failure);
            }
        };

        let waiting = Arc::new(Mutex::new(Some(HashMap::new())));
        let shared = Arc::clone(&waiting);
        thread::spawn(move || {
            // Ends with the container, for whatever reason.
            while let Ok(()) = deliver(&mut replies, &shared) {}
            // Dropping the senders tells everyone still waiting.
            *lock(&shared) = None;
        });
        Ok(Self {
            child,
            requests: Some(Mutex::new(requests)),
            waiting,
            next_id: AtomicU64::new(0),
            sizes,
        })
    }

    /// Like `host::play`. Can be called from several threads at once.
    pub fn play(&self, mics: &Signals, feedback: Option<&Feedback>) -> Result<Vec<f32>, Failure> {
        let feedback = feedback.cloned();
        let (done, samples) = self.ask(Work::Play { feedback }, mics)?;
        match done {
            Done::Played if samples.len() == mics[0].len() => Ok(samples),
            _ => Err(Failure::Tool(anyhow!("the sandbox sent the wrong reply"))),
        }
    }

    /// Like `host::instructions`.
    pub fn instructions(&self, mics: &Signals) -> Result<u64, Failure> {
        match self.ask(Work::Count, mics)?.0 {
            Done::Counted(count) => Ok(count),
            Done::Played => Err(Failure::Tool(anyhow!("the sandbox sent the wrong reply"))),
        }
    }

    fn ask(&self, work: Work, mics: &Signals) -> Result<(Done, Vec<f32>), Failure> {
        let gone = || anyhow!("the sandbox ended early; its limit is {LIFETIME:?}");
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let (sender, receiver) = mpsc::channel();
        lock(&self.waiting)
            .as_mut()
            .ok_or_else(gone)?
            .insert(id, sender);

        let requests = self.requests.as_ref().expect("only drop takes it");
        let send = || -> Result<()> {
            let mut requests = lock(requests);
            write_json(&mut *requests, &Request { id, work })?;
            for signal in mics {
                write_audio(&mut *requests, signal)?;
            }
            Ok(requests.flush()?)
        };
        send().with_context(gone)?;
        let (outcome, samples) = receiver.recv().map_err(|_| gone())?;
        Ok((Result::from(outcome)?, samples))
    }
}

impl Drop for Sandbox {
    fn drop(&mut self) {
        // The worker ends with its input, and `--rm` removes the container.
        self.requests = None;
        if !matches!(
            process::wait(&mut self.child, Duration::from_secs(20)),
            Ok(Some(_))
        ) {
            eprintln!("warning: a sandbox did not stop by itself; podman will end it");
        }
    }
}

/// Passes one reply to whoever asked for it.
fn deliver(replies: &mut impl Read, waiting: &Waiting) -> Result<()> {
    let reply: Reply = read_json(replies)?;
    let samples = match reply.outcome {
        Outcome::Ok(Done::Played) => read_audio(replies)?,
        _ => Vec::new(),
    };
    let sender = lock(waiting)
        .as_mut()
        .and_then(|waiting| waiting.remove(&reply.id))
        .context("a reply that nobody asked for")?;
    // Nobody listens if the asking thread gave up.
    let _ = sender.send((reply.outcome, samples));
    Ok(())
}

/// The inside of the container: builds one candidate, then plays signals through it until
/// the input ends.
pub fn worker() -> Result<()> {
    let mut requests = BufReader::new(io::stdin());
    // Not `Stdout`, whose line buffering would split audio into many writes.
    let replies = Mutex::new(BufWriter::with_capacity(1 << 20, io::stdout()));
    {
        let mut replies = lock(&replies);
        let fingerprint = fingerprint();
        write_json(&mut *replies, &Hello { fingerprint })?;
        replies.flush()?;
    }

    let BuildRequest { source, timeout } = read_json(&mut requests)?;
    let weights = read_frame(&mut requests)?;
    let built = build(&Program { source, weights }, timeout);
    let (outcome, built) = match built {
        Ok(built) => (Outcome::Ok(built.sizes), Some(built)),
        Err(failure) => (Outcome::from(Err(failure)), None),
    };
    {
        let mut replies = lock(&replies);
        write_json(&mut *replies, &outcome)?;
        replies.flush()?;
    }
    let Some(built) = built else { return Ok(()) };

    thread::scope(|scope| {
        // `crosim` outside never has more requests open than it has threads.
        while let Some(request) = next_request(&mut requests)? {
            let mut mics = Signals::default();
            for signal in &mut mics {
                *signal = read_audio(&mut requests)?;
            }
            let (built, replies) = (&built, &replies);
            scope.spawn(move || {
                let (outcome, samples) = answer(built, &request.work, &mics);
                let id = request.id;
                let send = || -> Result<()> {
                    let mut replies = lock(replies);
                    write_json(&mut *replies, &Reply { id, outcome })?;
                    if let Some(samples) = samples {
                        write_audio(&mut *replies, &samples)?;
                    }
                    Ok(replies.flush()?)
                };
                if let Err(e) = send() {
                    eprintln!("cannot reply: {e:#}");
                }
            });
        }
        Ok(())
    })
}

fn answer(built: &Built, work: &Work, mics: &Signals) -> (Outcome<Done>, Option<Vec<f32>>) {
    match work {
        Work::Play { feedback } => {
            match host::play(&built.host, mics, feedback.as_ref(), TIMEOUT) {
                Ok(samples) => (Outcome::Ok(Done::Played), Some(samples)),
                Err(failure) => (Outcome::from(Err(failure)), None),
            }
        }
        Work::Count => {
            let count = host::instructions(&built.host, mics, TIMEOUT);
            (Outcome::from(count.map(Done::Counted)), None)
        }
    }
}

/// `None` at the end of the input.
fn next_request(requests: &mut impl io::BufRead) -> Result<Option<Request>> {
    if requests.fill_buf()?.is_empty() {
        return Ok(None);
    }
    read_json(requests).map(Some)
}

fn lock<T>(mutex: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

fn write_frame(out: &mut impl Write, bytes: &[u8]) -> Result<()> {
    let length = u32::try_from(bytes.len())?;
    ensure!(length <= MAX_FRAME_BYTES, "a frame of {length} bytes");
    out.write_all(&length.to_le_bytes())?;
    Ok(out.write_all(bytes)?)
}

fn read_frame(input: &mut impl Read) -> Result<Vec<u8>> {
    let mut length = [0; 4];
    input.read_exact(&mut length)?;
    let length = u32::from_le_bytes(length);
    if length > MAX_FRAME_BYTES {
        bail!("a frame of {length} bytes");
    }
    let mut bytes = vec![0; length as usize];
    input.read_exact(&mut bytes)?;
    Ok(bytes)
}

fn write_json(out: &mut impl Write, value: &impl Serialize) -> Result<()> {
    write_frame(out, &serde_json::to_vec(value)?)
}

fn read_json<T: DeserializeOwned>(input: &mut impl Read) -> Result<T> {
    Ok(serde_json::from_slice(&read_frame(input)?)?)
}

fn write_audio(out: &mut impl Write, samples: &[f32]) -> Result<()> {
    let bytes: Vec<u8> = samples.iter().flat_map(|x| x.to_le_bytes()).collect();
    write_frame(out, &bytes)
}

fn read_audio(input: &mut impl Read) -> Result<Vec<f32>> {
    let bytes = read_frame(input)?;
    let (samples, rest) = bytes.as_chunks();
    ensure!(rest.is_empty(), "audio with half a sample");
    Ok(samples.iter().map(|&x| f32::from_le_bytes(x)).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frames_survive_the_pipe_and_nonsense_is_refused() {
        let mut pipe = Vec::new();
        write_audio(&mut pipe, &[0.5, -1.0, f32::MIN_POSITIVE]).unwrap();
        write_json(
            &mut pipe,
            &Request {
                id: 7,
                work: Work::Count,
            },
        )
        .unwrap();
        let mut input = pipe.as_slice();
        assert_eq!(
            read_audio(&mut input).unwrap(),
            [0.5, -1.0, f32::MIN_POSITIVE]
        );
        assert_eq!(next_request(&mut input).unwrap().unwrap().id, 7);
        assert!(next_request(&mut input).unwrap().is_none());

        assert!(read_frame(&mut u32::MAX.to_le_bytes().as_slice()).is_err());
        assert!(read_frame(&mut [9, 0, 0, 0, 1].as_slice()).is_err());
    }

    #[test]
    fn rejections_keep_their_gate() {
        let rejected: Outcome<Sizes> = Outcome::from(Err(Failure::rejected("run", "crashed")));
        let json = serde_json::to_string(&rejected).unwrap();
        let back: Outcome<Sizes> = serde_json::from_str(&json).unwrap();
        let Err(Failure::Rejected { gate, detail }) = Result::from(back) else {
            panic!("expected a rejection");
        };
        assert_eq!((gate.as_str(), detail.as_str()), ("run", "crashed"));
    }
}
