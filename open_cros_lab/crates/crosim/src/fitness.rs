//! Turns scores from `score.py` into fitness (SPEC §7.2, §7.4).

use std::{collections::BTreeMap, fmt::Write, fs, path::Path};

use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use serde_json::json;

use crate::{
    scene::{Manifest, Placed},
    template::{RIVAL, Side, Stratum},
};

/// Weight on the worst scenes. Frozen before the first evolution run (SPEC §7.2).
const HARM_WEIGHT: f64 = 0.5;
/// Share of scenes that count as the worst.
const WORST_SHARE: f64 = 0.1;
/// A scene counts as harmed below this.
const HARM_DELTA: f64 = -0.05;
const WORST_LISTED: usize = 5;

#[derive(Deserialize)]
struct ScoreFile {
    settings: serde_json::Value,
    scenes: BTreeMap<String, BTreeMap<String, serde_json::Value>>,
}

/// One run's scores by scene, for each metric.
pub struct Scores {
    settings: serde_json::Value,
    scenes: BTreeMap<String, BTreeMap<String, serde_json::Value>>,
}

impl Scores {
    pub fn load(run: &Path) -> Result<Self> {
        let path = run.join("scores.json");
        let read = || -> Result<ScoreFile> { Ok(serde_json::from_slice(&fs::read(&path)?)?) };
        let file = read().with_context(|| format!("{} (run score.py first)", path.display()))?;
        Ok(Self {
            settings: file.settings,
            scenes: file.scenes,
        })
    }

    fn get(&self, scene: &str, metric: &str) -> Result<f64> {
        self.scenes
            .get(scene)
            .and_then(|scores| scores.get(metric)?.as_f64())
            .with_context(|| format!("scene {scene} has no {metric} score"))
    }

    /// Improvement over `unaided` in each scene, in the order of `scenes`.
    pub fn deltas(
        &self,
        unaided: &Self,
        scenes: &[(String, Manifest)],
        metric: &str,
    ) -> Result<Vec<f64>> {
        ensure!(
            self.settings == unaided.settings,
            "the two runs were scored with different settings"
        );
        scenes
            .iter()
            .map(|(hash, _)| Ok(self.get(hash, metric)? - unaided.get(hash, metric)?))
            .collect()
    }
}

pub struct Fitness {
    /// `J`: the mean over strata, less a penalty for the worst scenes.
    pub j: f64,
    /// Mean over strata with no penalty. The go/no-go rule in SPEC §8 uses this.
    pub mean_delta: f64,
    /// Mean improvement in each stratum, in the order of SPEC §4.2.
    pub strata: Vec<(Stratum, f64)>,
    /// Share of scenes made clearly worse.
    pub harm_rate: f64,
    /// Scenes from worst to best.
    pub ranking: Vec<usize>,
}

/// `deltas` must be in the same order as `strata`.
pub fn fitness(deltas: &[f64], strata: &[Stratum]) -> Fitness {
    assert_eq!(deltas.len(), strata.len());
    assert!(!deltas.is_empty());

    let mut groups: Vec<(Stratum, Vec<f64>)> = Vec::new();
    for (&delta, &stratum) in deltas.iter().zip(strata) {
        match groups.iter_mut().find(|(s, _)| *s == stratum) {
            Some((_, group)) => group.push(delta),
            None => groups.push((stratum, vec![delta])),
        }
    }
    groups.sort_by_key(|(stratum, _)| *stratum as u8);
    let strata: Vec<(Stratum, f64)> = groups.iter().map(|(s, group)| (*s, mean(group))).collect();

    let mut ranking: Vec<usize> = (0..deltas.len()).collect();
    ranking.sort_by(|&a, &b| deltas[a].total_cmp(&deltas[b]));
    let worst = (deltas.len() as f64 * WORST_SHARE).ceil() as usize;
    let harm: Vec<f64> = ranking[..worst]
        .iter()
        .map(|&i| (-deltas[i]).max(0.0))
        .collect();

    let means: Vec<f64> = strata.iter().map(|(_, delta)| *delta).collect();
    let mean_delta = mean(&means);
    Fitness {
        j: mean_delta - HARM_WEIGHT * mean(&harm),
        mean_delta,
        strata,
        harm_rate: deltas.iter().filter(|&&d| d < HARM_DELTA).count() as f64 / deltas.len() as f64,
        ranking,
    }
}

/// Describes a scene without anything that identifies it.
pub fn describe(scene: &Manifest) -> String {
    let place = |placed: &Placed| {
        let toward_deaf = match scene.deaf_side {
            Side::Left => placed.azimuth_deg,
            Side::Right => -placed.azimuth_deg,
        };
        match toward_deaf {
            a if a.abs() <= 45.0 => "front",
            a if a.abs() >= 135.0 => "behind",
            a if a > 0.0 => "deaf side",
            _ => "good side",
        }
    };
    let name = |placed: &Placed| match placed.kind.as_str() {
        RIVAL => "one other talker".to_owned(),
        kind => kind.to_owned(),
    };
    let rivals = scene.noise.iter().filter(|n| n.kind == RIVAL).count();
    let noise = match scene.noise.as_slice() {
        [one] => format!("{} {}", name(one), place(one)),
        _ if rivals > 1 => format!("{rivals} other talkers and quiet babble around"),
        many => format!("{} all around", many[0].kind),
    };
    let target = match scene.more_targets.len() {
        0 => format!("target {}", place(&scene.target)),
        _ => "two targets taking turns in front".to_owned(),
    };
    let snr = match scene.rival_snr_db {
        Some(snr_db) => format!("{snr_db:.0} dB against each of them"),
        None => format!("{:.0} dB SNR", scene.snr_db),
    };
    format!("{target}, {noise}, {snr}, {:.1} s reverb", scene.rt60_s)
}

/// Spearman rank correlation, with tied values sharing their mean rank.
pub fn rank_correlation(a: &[f64], b: &[f64]) -> f64 {
    assert_eq!(a.len(), b.len());
    let (a, b) = (ranks(a), ranks(b));
    let (mean_a, mean_b) = (mean(&a), mean(&b));
    let sum = |f: &dyn Fn(f64, f64) -> f64| -> f64 {
        a.iter()
            .zip(&b)
            .map(|(&x, &y)| f(x - mean_a, y - mean_b))
            .sum()
    };
    sum(&|x, y| x * y) / (sum(&|x, _| x * x) * sum(&|_, y| y * y)).sqrt()
}

fn ranks(values: &[f64]) -> Vec<f64> {
    values
        .iter()
        .map(|v| {
            let below = values.iter().filter(|x| *x < v).count();
            let equal = values.iter().filter(|x| *x == v).count();
            below as f64 + (equal - 1) as f64 / 2.0
        })
        .collect()
}

fn mean(values: &[f64]) -> f64 {
    values.iter().sum::<f64>() / values.len() as f64
}

/// The numbers behind `report`, for other programs.
pub fn report_json(
    scenes: &[(String, Manifest)],
    metrics: &[String],
    runs: &[(String, Vec<Vec<f64>>)],
) -> serde_json::Value {
    let strata: Vec<Stratum> = scenes.iter().map(|(_, m)| m.stratum).collect();
    runs.iter()
        .map(|(name, deltas)| {
            let results: serde_json::Map<_, _> = metrics
                .iter()
                .zip(deltas)
                .map(|(metric, deltas)| {
                    let f = fitness(deltas, &strata);
                    let worst: Vec<_> = f
                        .ranking
                        .iter()
                        .take(WORST_LISTED)
                        .map(|&i| json!({"delta": deltas[i], "scene": describe(&scenes[i].1)}))
                        .collect();
                    let strata: Vec<_> = f
                        .strata
                        .iter()
                        .map(|(stratum, delta)| json!({"stratum": stratum, "delta": delta}))
                        .collect();
                    let result = json!({
                        "j": f.j,
                        "mean_delta": f.mean_delta,
                        "harm_rate": f.harm_rate,
                        "strata": strata,
                        "worst": worst,
                    });
                    (metric.clone(), result)
                })
                .collect();
            json!({"run": name, "metrics": results})
        })
        .collect()
}

/// Markdown report on several runs, each a name with its deltas for each metric.
pub fn report(
    scenes: &[(String, Manifest)],
    metrics: &[String],
    runs: &[(String, Vec<Vec<f64>>)],
) -> String {
    let strata: Vec<Stratum> = scenes.iter().map(|(_, m)| m.stratum).collect();
    let mut text = String::new();
    let mut line = |s: String| writeln!(text, "{s}").expect("writing to a string cannot fail");

    line(format!(
        "{} scenes. Improvement over no device.",
        scenes.len()
    ));
    let mut js = vec![Vec::new(); metrics.len()];
    for (m, metric) in metrics.iter().enumerate() {
        let results: Vec<Fitness> = runs
            .iter()
            .map(|(_, deltas)| fitness(&deltas[m], &strata))
            .collect();
        js[m] = results.iter().map(|f| f.j).collect();

        line(format!("\n## {metric}\n"));
        let names: Vec<String> = results[0]
            .strata
            .iter()
            .map(|(s, _)| {
                serde_json::to_value(s)
                    .expect("a name")
                    .as_str()
                    .unwrap_or("")
                    .into()
            })
            .collect();
        line(format!(
            "| Run | J | Mean | Harmed | {} |",
            names.join(" | ")
        ));
        line(format!("|{}", " --- |".repeat(4 + names.len())));
        for ((name, _), f) in runs.iter().zip(&results) {
            let cells: Vec<String> = f.strata.iter().map(|(_, d)| format!("{d:+.3}")).collect();
            line(format!(
                "| {name} | {:+.3} | {:+.3} | {:.0}% | {} |",
                f.j,
                f.mean_delta,
                100.0 * f.harm_rate,
                cells.join(" | ")
            ));
        }
        for ((name, deltas), f) in runs.iter().zip(&results) {
            line(format!("\nWorst scenes for {name}:\n"));
            for &i in f.ranking.iter().take(WORST_LISTED) {
                line(format!(
                    "- {:+.3}: {}",
                    deltas[m][i],
                    describe(&scenes[i].1)
                ));
            }
        }
    }

    // SPEC §7.1: a cheap screen must rank algorithms the way HASPI does.
    if metrics.len() == 2 && runs.len() > 2 {
        let pooled = |m: usize| -> Vec<f64> {
            runs.iter()
                .flat_map(|(_, deltas)| deltas[m].clone())
                .collect()
        };
        line(format!(
            "\n## {} against {}\n\nRank correlation of J across the {} runs: {:.2}. \
             Of single scenes, all runs together: {:.2}.",
            metrics[0],
            metrics[1],
            runs.len(),
            rank_correlation(&js[0], &js[1]),
            rank_correlation(&pooled(0), &pooled(1)),
        ));
    }
    text
}

#[cfg(test)]
mod tests {
    use super::*;
    use Stratum::*;

    #[test]
    fn mute_scores_exactly_zero() {
        let f = fitness(&[0.0; 14], &[DeafQuiet; 14]);
        assert_eq!((f.j, f.harm_rate), (0.0, 0.0));
    }

    #[test]
    fn strata_count_equally_and_the_worst_tenth_is_penalized() {
        // 15 scenes at +0.2 and 5 at -0.1. The worst tenth is two scenes at -0.1.
        let deltas: Vec<f64> = (0..20).map(|i| if i < 15 { 0.2 } else { -0.1 }).collect();
        let strata: Vec<Stratum> = (0..20)
            .map(|i| if i < 15 { DeafQuiet } else { FrontQuiet })
            .collect();
        let f = fitness(&deltas, &strata);
        assert!((f.j - ((0.2 - 0.1) / 2.0 - 0.5 * 0.1)).abs() < 1e-12);
        assert_eq!(f.harm_rate, 0.25);
        assert_eq!(f.ranking[0], 15);
        assert_eq!(f.strata.len(), 2);
    }

    #[test]
    fn scenes_that_improve_are_never_a_penalty() {
        let f = fitness(&[0.1, 0.3], &[DeafQuiet; 2]);
        assert!((f.j - 0.2).abs() < 1e-12);
    }

    #[test]
    fn rank_correlation_ignores_scale_and_handles_ties() {
        assert!((rank_correlation(&[1.0, 2.0, 9.0], &[-5.0, 0.0, 0.1]) - 1.0).abs() < 1e-12);
        assert!((rank_correlation(&[1.0, 2.0, 3.0], &[3.0, 2.0, 1.0]) + 1.0).abs() < 1e-12);
        let tied = rank_correlation(&[1.0, 1.0, 2.0], &[1.0, 2.0, 3.0]);
        assert!((tied - 0.866).abs() < 0.001, "{tied}");
    }
}
