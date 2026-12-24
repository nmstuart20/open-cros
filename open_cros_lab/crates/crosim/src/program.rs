//! A candidate as its author hands it in.

use std::{fs, path::Path};

use anyhow::{Context, Result};

/// Next to `name.rs`, a candidate may have `name.weights`: numbers it learned from data,
/// in whatever layout its source expects.
const WEIGHTS_EXTENSION: &str = "weights";

pub struct Program {
    pub source: String,
    /// What the source sees as `crate::WEIGHTS`. Empty if it has none.
    pub weights: Vec<u8>,
}

impl Program {
    pub fn load(path: &Path) -> Result<Self> {
        let read = || -> Result<Self> {
            let weights = path.with_extension(WEIGHTS_EXTENSION);
            Ok(Self {
                source: fs::read_to_string(path)?,
                weights: match fs::exists(&weights)? {
                    true => fs::read(&weights)?,
                    false => Vec::new(),
                },
            })
        };
        read().with_context(|| format!("candidate {}", path.display()))
    }
}

impl From<&str> for Program {
    fn from(source: &str) -> Self {
        Self {
            source: source.into(),
            weights: Vec::new(),
        }
    }
}
