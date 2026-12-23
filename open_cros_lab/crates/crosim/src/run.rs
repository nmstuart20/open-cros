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

#[derive(Clone, Copy)]
pub enum Device<'a> {
    None,
    /// The program built from a candidate.
    Candidate(&'a Path),
    /// O2, which uses the clean stems.
    IdealMask {
        gain_db: f64,
    },
}

pub struct Scene {
    pub hash: String,
    pub manifest: Manifest,
    folder: PathBuf,
}

/// Reads manifests from `crosim gen`, each with its scene hash.
pub fn load_manifests(path: &Path) -> Result<Vec<(String, Manifest)>> {
    let read = || -> Result<_> {
        fs::read_to_string(path)?
            .lines()
            .map(|line| Ok((sha256_hex(line.as_bytes()), serde_json::from_str(line)?)))
            .collect()
    };
    read().with_context(|| format!("scenes {}", path.display()))
}

/// Finds the audio that `render.py` made for each manifest.
pub fn load_scenes(manifests: &Path, cache: &Path) -> Result<Vec<Scene>> {
    load_manifests(manifests)?
        .into_iter()
        .map(|(hash, manifest)| {
            let folder = cache.join(&hash);
            ensure!(
                folder.is_dir(),
                "{} is missing; run render.py on these scenes first",
                folder.display()
            );
            Ok(Scene {
                hash,
                manifest,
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

    /// The good ear in this scene, in pascals. `delay` is the device's own, in samples.
    pub fn ear(&self, device: Device, delay: usize) -> Result<Vec<f32>, Failure> {
        let stems = self.stems()?;
        let snr_db = self.manifest.snr_db;
        let unaided = stems.unaided(snr_db);
        let output = match device {
            Device::None => return Ok(unaided),
            Device::Candidate(host) => {
                let (good, deaf) = stems.microphones(snr_db, self.manifest.seed);
                play(host, &good, &deaf, TIMEOUT)?
            }
            Device::IdealMask { gain_db } => stems.ideal_mask(snr_db, gain_db),
        };
        Ok(aided(&unaided, &output, delay))
    }
}

/// Runs every scene, several at once, and writes `<out>/<scene hash>.wav`.
///
/// Writes nothing unless every scene succeeds.
pub fn run(scenes: &[Scene], device: Device, delay: usize, out: &Path) -> Result<(), Failure> {
    let next = AtomicUsize::new(0);
    let worker = || -> Result<Vec<(&Scene, Vec<f32>)>, Failure> {
        let mut done = Vec::new();
        while let Some(scene) = scenes.get(next.fetch_add(1, Ordering::Relaxed)) {
            match scene.ear(device, delay) {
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
