//! Turns rendered scenes into what the good ear hears.

use std::{
    fs,
    path::{Path, PathBuf},
    sync::atomic::{AtomicUsize, Ordering},
    thread,
};

use anyhow::{Context, Result, ensure};
use cros_abi::FS;

use crate::{
    Failure,
    catalog::sha256_hex,
    device::{Stems, aided},
    host::{TIMEOUT, play},
    scene::Manifest,
};

pub struct Scene {
    pub hash: String,
    pub manifest: Manifest,
    folder: PathBuf,
}

/// Reads manifests from `crosim gen` and finds their audio from `render.py`.
pub fn load_scenes(manifests: &Path, cache: &Path) -> Result<Vec<Scene>> {
    let text =
        fs::read_to_string(manifests).with_context(|| format!("scenes {}", manifests.display()))?;
    text.lines()
        .map(|line| {
            let hash = sha256_hex(line.as_bytes());
            let folder = cache.join(&hash);
            ensure!(
                folder.is_dir(),
                "{} is missing; run render.py on these scenes first",
                folder.display()
            );
            Ok(Scene {
                hash,
                manifest: serde_json::from_str(line)?,
                folder,
            })
        })
        .collect()
}

impl Scene {
    fn stems(&self) -> Result<Stems> {
        let read = |name: &str| -> Result<Vec<f32>> {
            let path = self.folder.join(name);
            let samples = read_wav(&path).with_context(|| path.display().to_string())?;
            ensure!(
                samples.len() as u64 == self.manifest.samples,
                "{} has the wrong length",
                path.display()
            );
            Ok(samples)
        };
        Ok(Stems {
            target_good: read("target_good.wav")?,
            target_deaf: read("target_deaf.wav")?,
            noise_good: read("noise_good.wav")?,
            noise_deaf: read("noise_deaf.wav")?,
        })
    }

    /// The good ear in this scene, in pascals: with the candidate in `host`, or with
    /// no device at all.
    pub fn ear(&self, host: Option<&Path>) -> Result<Vec<f32>, Failure> {
        let stems = self.stems()?;
        let unaided = stems.unaided(self.manifest.snr_db);
        let Some(host) = host else {
            return Ok(unaided);
        };
        let (good, deaf) = stems.microphones(self.manifest.snr_db, self.manifest.seed);
        Ok(aided(&unaided, &play(host, &good, &deaf, TIMEOUT)?))
    }
}

/// Runs every scene, several at once, and writes `<out>/<scene hash>.wav`.
///
/// Writes nothing unless every scene succeeds.
pub fn run(scenes: &[Scene], host: Option<&Path>, out: &Path) -> Result<(), Failure> {
    let next = AtomicUsize::new(0);
    let worker = || -> Result<Vec<(&Scene, Vec<f32>)>, Failure> {
        let mut done = Vec::new();
        while let Some(scene) = scenes.get(next.fetch_add(1, Ordering::Relaxed)) {
            match scene.ear(host) {
                Ok(ear) => done.push((scene, ear)),
                Err(failure) => {
                    // Stops the other workers after their current scene.
                    next.store(scenes.len(), Ordering::Relaxed);
                    return Err(failure);
                }
            }
        }
        Ok(done)
    };

    let workers = thread::available_parallelism()?.get();
    let finished: Vec<_> = thread::scope(|scope| {
        let handles: Vec<_> = (0..workers).map(|_| scope.spawn(worker)).collect();
        handles
            .into_iter()
            .map(|handle| handle.join().expect("worker does not panic"))
            .collect::<Result<_, _>>()
    })?;

    fs::create_dir_all(out)?;
    for (scene, ear) in finished.into_iter().flatten() {
        write_wav(&out.join(format!("{}.wav", scene.hash)), &ear)?;
    }
    Ok(())
}

const FORMAT: hound::WavSpec = hound::WavSpec {
    channels: 1,
    sample_rate: FS as u32,
    bits_per_sample: 32,
    sample_format: hound::SampleFormat::Float,
};

pub fn read_wav(path: &Path) -> Result<Vec<f32>> {
    let reader = hound::WavReader::open(path)?;
    ensure!(reader.spec() == FORMAT, "not mono float32 at {FS} Hz");
    Ok(reader.into_samples().collect::<Result<_, _>>()?)
}

pub fn write_wav(path: &Path, samples: &[f32]) -> Result<()> {
    let mut writer = hound::WavWriter::create(path, FORMAT)?;
    for &sample in samples {
        writer.write_sample(sample)?;
    }
    Ok(writer.finalize()?)
}
