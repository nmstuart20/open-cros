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
    gate::{Candidate, SceneDelays},
    scene::Manifest,
};

/// Lowest gain reported, so that silence is still a number.
const SILENT_DB: f64 = -60.0;

#[derive(Clone, Copy)]
pub enum Device<'a> {
    None,
    Candidate {
        candidate: &'a Candidate,
        /// Measure its delay in the scenes, because the gate's probes could not.
        measure_delay: bool,
    },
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

/// One scene's result.
struct Heard {
    /// In pascals.
    ear: Vec<f32>,
    /// Of the candidate's output and of the deaf-side microphone.
    energy: [f64; 2],
    delays: SceneDelays,
}

/// What a candidate did over all scenes.
pub struct Summary {
    /// How loud it was compared with the deaf-side microphone. `SILENT_DB` for silence.
    pub gain_db: f64,
    /// Only if it was asked for, and `None` for silence.
    pub delay: Option<usize>,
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
            target_ear_good: read("target_ear_good.wav")?,
            target_mic_good: read("target_mic_good.wav")?,
            target_mic_deaf: read("target_mic_deaf.wav")?,
            noise_ear_good: read("noise_ear_good.wav")?,
            noise_mic_good: read("noise_mic_good.wav")?,
            noise_mic_deaf: read("noise_mic_deaf.wav")?,
        })
    }

    /// The good ear in this scene. `delay` is the device's own, in samples.
    fn hear(&self, device: Device, delay: usize) -> Result<Heard, Failure> {
        let stems = self.stems()?;
        let snr_db = self.manifest.snr_db;
        let unaided = stems.unaided(snr_db);
        let mut energy = [0.0; 2];
        let mut delays = SceneDelays::default();
        let output = match device {
            Device::None => {
                return Ok(Heard {
                    ear: unaided,
                    energy,
                    delays,
                });
            }
            Device::Candidate {
                candidate,
                measure_delay,
            } => {
                let seed = self.manifest.seed;
                let (good, deaf) = stems.microphones(snr_db, seed);
                let output = candidate.play(&good, &deaf)?;
                if measure_delay {
                    let inputs = [good.as_slice(), &deaf];
                    delays = SceneDelays::measure(candidate, inputs, &output, seed.into())?;
                }
                energy = [&output, &deaf].map(|x| x.iter().map(|&x| f64::from(x).powi(2)).sum());
                output
            }
            Device::IdealMask { gain_db } => stems.ideal_mask(snr_db, gain_db),
        };
        Ok(Heard {
            ear: aided(&unaided, &output, delay),
            energy,
            delays,
        })
    }
}

/// Runs every scene, several at once, and writes `<out>/<scene hash>.wav`.
///
/// Writes nothing unless every scene succeeds.
pub fn run(scenes: &[Scene], device: Device, delay: usize, out: &Path) -> Result<Summary, Failure> {
    let next = AtomicUsize::new(0);
    let worker = || -> Result<Vec<(&Scene, Heard)>, Failure> {
        let mut done = Vec::new();
        while let Some(scene) = scenes.get(next.fetch_add(1, Ordering::Relaxed)) {
            match scene.hear(device, delay) {
                Ok(heard) => done.push((scene, heard)),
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

    let mut finished: Vec<_> = finished.into_iter().flatten().collect();
    let mut delays = SceneDelays::default();
    for (_, heard) in &mut finished {
        delays.add(std::mem::take(&mut heard.delays));
    }
    let delay = delays.delay()?;

    fs::create_dir_all(out)?;
    let mut energy = [0.0; 2];
    for (scene, heard) in finished {
        write_wav(&out.join(format!("{}.wav", scene.hash)), &heard.ear)?;
        energy = [energy[0] + heard.energy[0], energy[1] + heard.energy[1]];
    }
    let gain_db = 10.0 * libm::log10(energy[0] / energy[1].max(f64::MIN_POSITIVE));
    Ok(Summary {
        gain_db: gain_db.max(SILENT_DB),
        delay,
    })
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
