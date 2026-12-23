//! Compiles a candidate through the `cros-candidate` shim.

use std::{
    env, fs,
    io::{self, Read},
    os::unix::process::CommandExt,
    path::Path,
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};

use rustix::process::{Pid, Signal, kill_process_group};

#[derive(Debug)]
pub enum BuildError {
    /// The candidate does not compile or does not fit the contract.
    Rejected(String),
    /// The compiler ran past the time limit, for example on endless const code.
    TimedOut(Duration),
    /// The toolchain could not run, so nothing is known about the candidate.
    Tool(io::Error),
}

impl From<io::Error> for BuildError {
    fn from(e: io::Error) -> Self {
        Self::Tool(e)
    }
}

/// Compiles `source` without linting it. Lint first.
///
/// Takes text rather than a path so that what was linted is what gets built.
pub fn build(source: &str, timeout: Duration) -> Result<(), BuildError> {
    let workspace = Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).canonicalize()?;
    let target_dir = workspace.join("target/gate");
    fs::create_dir_all(&target_dir)?;

    let staged = tempfile::Builder::new()
        .suffix(".rs")
        .tempfile_in(&target_dir)?;
    fs::write(staged.path(), source)?;

    // Its own process group, so a timeout also ends the rustc that cargo started.
    let mut child = Command::new(env::var_os("CARGO").unwrap_or_else(|| "cargo".into()))
        .args(["build", "--release", "--locked", "--quiet"])
        .args(["--color", "never", "--package", "cros-candidate"])
        .arg("--target-dir")
        .arg(&target_dir)
        .env("CROS_CANDIDATE", staged.path())
        .current_dir(&workspace)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .process_group(0)
        .spawn()?;

    let mut pipe = child.stderr.take().expect("stderr is piped");
    let stderr = thread::spawn(move || {
        let mut bytes = Vec::new();
        pipe.read_to_end(&mut bytes).map(|_| bytes)
    });

    let deadline = Instant::now() + timeout;
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break status;
        }
        if Instant::now() >= deadline {
            kill_process_group(Pid::from_child(&child), Signal::KILL).map_err(io::Error::from)?;
            child.wait()?;
            return Err(BuildError::TimedOut(timeout));
        }
        thread::sleep(Duration::from_millis(20));
    };

    let stderr = stderr.join().expect("stderr reader does not panic")?;
    if status.success() {
        Ok(())
    } else {
        Err(BuildError::Rejected(
            String::from_utf8_lossy(&stderr).into_owned(),
        ))
    }
}
