//! The list of source recordings that scenes draw from (SPEC §4.4, §4.5).
//!
//! ```toml
//! [[source]]
//! path = "speech/1089-0001.wav"   # relative to this file; 16 kHz mono WAV
//! kind = "speech"                 # or a noise kind, such as "babble"
//! groups = ["librispeech-1089"]   # every talker or recording heard in it
//! split = "screen"
//! pitch_hz = 118.5                # median voice pitch; for single talkers only
//! ```

use std::{
    collections::HashMap,
    fs,
    io::Cursor,
    path::{Path, PathBuf},
};

use anyhow::{Context, Result, ensure};
use clap::ValueEnum;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize, ValueEnum)]
#[serde(rename_all = "snake_case")]
pub enum Split {
    /// For training networks. Nothing is ever scored on it.
    Train,
    Screen,
    Select,
    Rank,
    Validation,
    Holdout,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CatalogFile {
    source: Vec<Entry>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    path: PathBuf,
    kind: String,
    groups: Vec<String>,
    split: Split,
    pitch_hz: Option<f64>,
}

#[derive(Clone, Debug)]
pub struct Source {
    pub path: String,
    pub kind: String,
    pub groups: Vec<String>,
    pub split: Split,
    pub sha256: String,
    pub samples: u64,
    pub pitch_hz: Option<f64>,
}

/// Reads the catalog and every file in it. Fails if two splits share a talker,
/// a recording or identical audio.
pub fn load(path: &Path) -> Result<Vec<Source>> {
    let read = || -> Result<Vec<Source>> {
        let file: CatalogFile = toml::from_str(&fs::read_to_string(path)?)?;
        let root = path.parent().unwrap_or(Path::new(""));
        let sources: Vec<Source> = file
            .source
            .into_iter()
            .map(|entry| read_source(root, entry))
            .collect::<Result<_>>()?;
        check_splits(&sources)?;
        Ok(sources)
    };
    read().with_context(|| format!("catalog {}", path.display()))
}

fn read_source(root: &Path, entry: Entry) -> Result<Source> {
    let path = entry.path.to_str().context("path is not UTF-8")?.to_owned();
    // An absolute path would put this machine's layout into every scene hash.
    ensure!(entry.path.is_relative(), "{path}: path must be relative");
    ensure!(!entry.groups.is_empty(), "{path}: groups is empty");

    let bytes = fs::read(root.join(&entry.path)).with_context(|| path.clone())?;
    let wav = hound::WavReader::new(Cursor::new(&bytes)).with_context(|| path.clone())?;
    let spec = wav.spec();
    ensure!(
        spec.channels == 1 && spec.sample_rate as usize == cros_abi::FS,
        "{path}: must be mono at {} Hz",
        cros_abi::FS
    );

    Ok(Source {
        samples: u64::from(wav.duration()),
        sha256: sha256_hex(&bytes),
        path,
        kind: entry.kind,
        groups: entry.groups,
        split: entry.split,
        pitch_hz: entry.pitch_hz,
    })
}

fn check_splits(sources: &[Source]) -> Result<()> {
    let mut seen: HashMap<&str, &Source> = HashMap::new();
    for source in sources {
        for key in source.groups.iter().chain([&source.sha256]) {
            let first = *seen.entry(key).or_insert(source);
            ensure!(
                first.split == source.split,
                "{} ({:?}) and {} ({:?}) share `{key}` across splits",
                first.path,
                first.split,
                source.path,
                source.split
            );
        }
    }
    Ok(())
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}
