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
use tempfile::{NamedTempFile, TempPath};

use crate::{Failure, process};

const TARGET: &str = "thumbv7em-none-eabihf";
/// Builds that can run at once, each in its own folder.
const SLOTS: usize = 4;
const MAX_LOG_BYTES: u64 = 64 * 1024;

#[derive(Debug)]
pub struct Built {
    /// Runs the candidate on this computer. Deleted on drop.
    pub host: TempPath,
    /// Constant data in the target image.
    pub table_bytes: u64,
}

/// Compiles `source` for this computer and for the target, without linting it.
/// Lint first.
///
/// Takes text rather than a path so that what was linted is what gets built.
/// `timeout` applies to each of the two builds.
pub fn build(source: &str, timeout: Duration) -> Result<Built, Failure> {
    let workspace = Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")).canonicalize()?;
    // Every candidate in a folder builds to the same path, so the lock is held until
    // ours has been copied out.
    let (target_dir, _lock) = lock_slot(&workspace.join("target/gate"))?;

    let staged = tempfile::Builder::new()
        .suffix(".rs")
        .tempfile_in(&target_dir)?;
    fs::write(staged.path(), source)?;

    let cargo = |args: &[&str]| -> Result<(), Failure> {
        let mut child = process::spawn(
            Command::new(env::var_os("CARGO").unwrap_or_else(|| "cargo".into()))
                .args(["build", "--release", "--locked", "--quiet"])
                .args(["--color", "never", "--package", "cros-candidate"])
                .args(args)
                .arg("--target-dir")
                .arg(&target_dir)
                .env("CROS_CANDIDATE", staged.path())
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
            Err(Failure::rejected("build", String::from_utf8_lossy(&log)))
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
        table_bytes: constant_bytes(&image)?,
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

/// Loaded data that is neither code nor writable.
fn constant_bytes(image: &[u8]) -> object::Result<u64> {
    let kind = elf::SHF_ALLOC | elf::SHF_WRITE | elf::SHF_EXECINSTR;
    Ok(object::File::parse(image)?
        .sections()
        // Tables for unwinding, which firmware never does.
        .filter(|s| !s.name().is_ok_and(|name| name.starts_with(".ARM")))
        .filter(|s| {
            matches!(s.flags(), SectionFlags::Elf { sh_flags, .. }
                if sh_flags & kind == elf::SHF_ALLOC)
        })
        .map(|s| s.size())
        .sum())
}
