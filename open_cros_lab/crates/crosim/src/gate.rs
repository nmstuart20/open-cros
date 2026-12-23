//! The checks a candidate must pass before it is scored (SPEC §6.2, §6.3).

use std::{path::Path, time::Duration};

use cros_abi::{FS, MAX_DELAY, MAX_TABLE_BYTES};
use rand_chacha::{ChaCha8Rng, rand_core::SeedableRng};

use crate::{
    Failure,
    build::{Built, build},
    device::{FULL_SCALE_PA, gaussian},
    host::{TIMEOUT, play},
    lint::lint,
};

const BUILD_TIMEOUT: Duration = Duration::from_secs(60);

/// Probe noise at the good and deaf side, in dB SPL. An algorithm that turns itself
/// down on some of these should still play on others.
const PROBES: [(f64, f64); 3] = [(65.0, 65.0), (50.0, 70.0), (70.0, 50.0)];
const PROBE_SAMPLES: usize = FS / 2;

/// Longest delay that is measured rather than reported as unrelated output: 100 ms.
const MAX_LAG: usize = FS / 10;

/// Unrelated noise this long correlates at about 0.05 at most.
const MIN_CORRELATION: f64 = 0.1;

#[derive(Debug)]
pub struct Passed {
    pub built: Built,
    /// Samples the algorithm adds, or `None` if it stayed silent on every probe.
    pub delay: Option<usize>,
}

pub fn check(source: &str) -> Result<Passed, Failure> {
    let violations = lint(source);
    if !violations.is_empty() {
        let lines: Vec<String> = violations.iter().map(ToString::to_string).collect();
        return Err(Failure::rejected("lint", lines.join("\n")));
    }

    let built = build(source, BUILD_TIMEOUT)?;
    if built.table_bytes > MAX_TABLE_BYTES as u64 {
        return Err(Failure::rejected(
            "tables",
            format!(
                "constant tables take {} bytes; the limit is {MAX_TABLE_BYTES}",
                built.table_bytes
            ),
        ));
    }

    let delay = measure_delay(&built.host)?;
    if delay.is_some_and(|delay| delay > MAX_DELAY) {
        return Err(Failure::rejected(
            "delay",
            format!(
                "adds {} samples of delay; the limit is {MAX_DELAY}",
                delay.unwrap_or_default()
            ),
        ));
    }
    Ok(Passed { built, delay })
}

/// The longest delay over all probes.
fn measure_delay(host: &Path) -> Result<Option<usize>, Failure> {
    let mut longest = None;
    for (seed, (good_db, deaf_db)) in PROBES.into_iter().enumerate() {
        let mut rng = ChaCha8Rng::seed_from_u64(seed as u64);
        let mut noise = |db_spl: f64| -> Vec<f32> {
            let gain = 20e-6 * libm::pow(10.0, db_spl / 20.0) / f64::from(FULL_SCALE_PA);
            (0..PROBE_SAMPLES)
                .map(|_| (gain * gaussian(&mut rng)) as f32)
                .collect()
        };
        // Independent, unlike real microphones, so that sound from one side can't be
        // mistaken for delayed sound from the other.
        let (good, deaf) = (noise(good_db), noise(deaf_db));
        let output = play(host, &good, &deaf, TIMEOUT)?;

        let loudest_input = energy(&good).max(energy(&deaf));
        if energy(&output) < 1e-6 * loudest_input {
            continue;
        }
        let (correlation, lag) = [&good, &deaf]
            .into_iter()
            .map(|input| best_lag(&output, input))
            .max_by(|a, b| a.0.total_cmp(&b.0))
            .expect("there are two inputs");
        if correlation < MIN_CORRELATION {
            return Err(Failure::rejected(
                "delay",
                "the output does not follow either input within 100 ms",
            ));
        }
        longest = longest.max(Some(lag));
    }
    Ok(longest)
}

/// Strongest normalized correlation, and the delay at which it occurs.
fn best_lag(output: &[f32], input: &[f32]) -> (f64, usize) {
    let scale = (energy(output) * energy(input)).sqrt();
    (0..=MAX_LAG)
        .map(|lag| {
            let sum: f64 = output[lag..]
                .iter()
                .zip(input)
                .map(|(&y, &x)| f64::from(y) * f64::from(x))
                .sum();
            (sum.abs() / scale, lag)
        })
        .max_by(|a, b| a.0.total_cmp(&b.0))
        .expect("there is at least one lag")
}

fn energy(x: &[f32]) -> f64 {
    x.iter().map(|&x| f64::from(x).powi(2)).sum()
}
