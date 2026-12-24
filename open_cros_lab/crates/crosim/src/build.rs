//! Compiles a candidate through the `cros-candidate` shim.

use std::{
    env,
    fs::{self, File},
    io,
    path::{Path, PathBuf},
    process::{Command, Stdio, id},
    time::Duration,
};

use anyhow::Context;
use object::{Object, ObjectSection, SectionFlags, elf};
use serde::{Deserialize, Serialize};
use tempfile::{NamedTempFile, TempPath};

use crate::{Failure, process, program::Program};

const TARGET: &str = "thumbv7em-none-eabihf";
/// Builds that can run at once, each in its own folder.
const SLOTS: usize = 4;
const MAX_LOG_BYTES: u64 = 64 * 1024;
/// Overrides where builds go. The sandbox needs this because its copy of the
/// workspace is read-only.
const BUILD_DIR_VARIABLE: &str = "CROSIM_BUILD_DIR";

#[derive(Debug)]
pub struct Built {
    /// Runs the candidate on this computer. Deleted on drop.
    pub host: TempPath,
    pub sizes: Sizes,
}

/// Bytes in the target image.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Sizes {
    /// Constant data.
    pub tables: u64,
    /// `Algo`, which is the only writable data.
    pub state: u64,
}

/// Compiles a candidate for this computer and for the target, without linting it.
/// Lint first.
///
/// Takes its contents rather than a path so that what was linted is what gets built.
/// `timeout` applies to each of the two builds.
pub fn build(program: &Program, timeout: Duration) -> Result<Built, Failure> {
    let workspace = Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).canonicalize()?;
    // Every candidate in a folder builds to the same path, so the lock is held until
    // ours has been copied out.
    let root = env::var_os(BUILD_DIR_VARIABLE)
        .map_or_else(|| workspace.join("target/gate"), PathBuf::from);
    let (target_dir, _lock) = lock_slot(&root)?;

    let stage = |suffix: &str, contents: &[u8]| -> io::Result<NamedTempFile> {
        let file = tempfile::Builder::new()
            .suffix(suffix)
            .tempfile_in(&target_dir)?;
        fs::write(file.path(), contents)?;
        Ok(file)
    };
    let source = stage(".rs", program.source.as_bytes())?;
    let weights = stage(".weights", &program.weights)?;

    let cargo = |args: &[&str]| -> Result<(), Failure> {
        let mut child = process::spawn(
            Command::new(env::var_os("CARGO").unwrap_or_else(|| "cargo".into()))
                .args(["build", "--release", "--locked", "--quiet"])
                .args(["--color", "never", "--package", "cros-candidate"])
                .args(args)
                .arg("--target-dir")
                .arg(&target_dir)
                .env("CROS_CANDIDATE", source.path())
                .env("CROS_WEIGHTS", weights.path())
                .current_dir(&workspace)
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::piped()),
        )
        .context("cannot start cargo")?;
        let log = process::drain(child.stderr.take().expect("stderr is piped"), MAX_LOG_BYTES);

        // Endless const code would otherwise compile forever.
        let Some(status) = process::wait(&mut child, timeout)? else {
            return Err(Failure::rejected(
                "build",
                format!("did not finish in {timeout:?}"),
            ));
        };
        let log = log.join().expect("reader does not panic")?;
        if status.success() {
            Ok(())
        } else {
            let log = without_folders(&String::from_utf8_lossy(&log));
            Err(Failure::rejected("build", log))
        }
    };

    cargo(&["--bin", "candidate-host", "--features", "host"])?;
    let host = NamedTempFile::new()?.into_temp_path();
    fs::copy(target_dir.join("release/candidate-host"), &host)?;

    cargo(&[
        "--bin",
        "candidate-image",
        "--features",
        "image",
        "--target",
        TARGET,
    ])?;
    let image = fs::read(target_dir.join(TARGET).join("release/candidate-image"))?;

    Ok(Built {
        host,
        sizes: sizes(&image)?,
    })
}

/// Takes a free build folder, or waits for one.
fn lock_slot(root: &Path) -> io::Result<(PathBuf, File)> {
    let open = |slot: usize| {
        let folder = root.join(slot.to_string());
        fs::create_dir_all(&folder)?;
        let lock = File::create(folder.join("crosim.lock"))?;
        io::Result::Ok((folder, lock))
    };
    for slot in 0..SLOTS {
        let (folder, lock) = open(slot)?;
        if lock.try_lock().is_ok() {
            return Ok((folder, lock));
        }
    }
    let (folder, lock) = open(id() as usize % SLOTS)?;
    lock.lock()?;
    Ok((folder, lock))
}

/// Shortens the path of the candidate in compiler messages to its file name. Whoever
/// wrote the candidate has no use for this computer's folders.
pub fn without_folders(log: &str) -> String {
    log.split_inclusive(char::is_whitespace)
        .map(|word| match word.find("/candidate.rs") {
            Some(end) => &word[end + 1..],
            None => word,
        })
        .collect()
}

fn sizes(image: &[u8]) -> object::Result<Sizes> {
    let kind = elf::SHF_ALLOC | elf::SHF_WRITE | elf::SHF_EXECINSTR;
    let image = object::File::parse(image)?;
    let total = |wanted: elf::SectionFlags| -> u64 {
        image
            .sections()
            // Tables for unwinding, which firmware never does.
            .filter(|s| !s.name().is_ok_and(|name| name.starts_with(".ARM")))
            .filter(|s| {
                matches!(s.flags(), SectionFlags::Elf { sh_flags, .. }
                    if sh_flags & kind == wanted)
            })
            .map(|s| s.size())
            .sum()
    };
    Ok(Sizes {
        tables: total(elf::SHF_ALLOC),
        state: total(elf::SHF_ALLOC | elf::SHF_WRITE),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compiler_messages_lose_their_folders() {
        assert_eq!(
            without_folders("error: x\n  --> /a/b c/out/candidate.rs:3:5\n  |"),
            "error: x\n  --> /a/b candidate.rs:3:5\n  |"
        );
        assert_eq!(
            without_folders(" --> /a/candidate.rs:3:5\n"),
            " --> candidate.rs:3:5\n"
        );
    }
}
