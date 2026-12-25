use std::{
    collections::HashSet,
    fs,
    path::{Path, PathBuf},
    process::ExitCode,
};

use anyhow::{Context, Result, anyhow, ensure};
use clap::{Args, Parser, Subcommand};
use crosim::{
    Failure,
    build::Sizes,
    catalog::{self, Split, sha256_hex},
    device::FIXED_DELAY,
    feedback::{ENOUGH_MARGIN_DB, Feedback, MOST_MARGIN_DB},
    fitness::{Scores, report, report_json},
    gate::{self, Place},
    program::Program,
    run::{Device, Summary, load_manifests, load_scenes, run},
    sandbox,
    scene::{self, Inputs, Manifest},
    template::{Side, Template},
};

/// The candidate broke a rule.
const REJECTED: u8 = 1;
/// The command itself failed. Clap also uses 2 for bad arguments.
const TOOL_ERROR: u8 = 2;

#[derive(Parser)]
#[command(about = "Offline simulator and scoring harness for one-ear hearing")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Check that a candidate follows every rule: source, build, size, output and
    /// delay. Exits 0 on pass, 1 if the candidate is rejected and 2 if the check
    /// could not run.
    ///
    /// If `name.weights` lies next to `name.rs`, the candidate gets it as
    /// `crate::WEIGHTS`.
    ///
    /// This compiles the candidate and runs it. Use `--sandbox` for code from others.
    Gate {
        candidate: PathBuf,
        #[command(flatten)]
        place: PlaceArgs,
        #[command(flatten)]
        feedback: FeedbackArgs,
    },
    /// Gate a candidate, then write what the good ear hears with it in each scene, and
    /// `run.json` with what the gate measured. Exits like `gate`.
    Run {
        candidate: PathBuf,
        #[command(flatten)]
        place: PlaceArgs,
        #[command(flatten)]
        feedback: FeedbackArgs,
        /// Let the ear hear what the device plays when its microphones hear the speaker.
        /// Scores are only comparable without this.
        #[arg(long)]
        closed_loop: bool,
        #[command(flatten)]
        scenes: SceneArgs,
    },
    /// Write what the good ear hears in each scene with no device.
    Unaided {
        #[command(flatten)]
        scenes: SceneArgs,
    },
    /// Write what the good ear hears with an ideal mask, a rough ceiling for
    /// filtering (O2). It cheats by using the clean sounds.
    Oracle {
        #[command(flatten)]
        scenes: SceneArgs,
        /// Gain on the masked sound. Louder helps, up to the limiter's ceiling.
        #[arg(long, default_value_t = 12.0, allow_negative_numbers = true)]
        gain_db: f64,
    },
    /// Compare runs that score.py has scored, as Markdown.
    Report {
        /// Folders from `run` or `oracle`
        #[arg(required = true)]
        runs: Vec<PathBuf>,
        /// Manifests from `crosim gen`
        #[arg(long)]
        scenes: PathBuf,
        /// Folder from `unaided`
        #[arg(long)]
        unaided: PathBuf,
        /// Also report O1: in each scene, the better of this run and no device
        #[arg(long)]
        o1: Option<PathBuf>,
        #[arg(long, num_args = 1.., default_values = ["stoi", "haspi"])]
        metrics: Vec<String>,
        /// Print JSON instead
        #[arg(long)]
        json: bool,
    },
    /// Expand templates into scene manifests, one line of JSON each. The hash of
    /// a scene is the SHA-256 of its line.
    Gen(GenArgs),
    /// The inside of the sandbox. Only its container runs this.
    #[command(hide = true)]
    Worker,
}

#[derive(Args)]
struct PlaceArgs {
    /// Compile and run the candidate in a container with no network and no access to
    /// this computer's files. Needs Podman and the image from `Containerfile`.
    #[arg(long)]
    sandbox: bool,
}

#[derive(Args)]
struct FeedbackArgs {
    /// Path from the speaker back to each microphone, as JSON. Without one, assumed values
    /// are used, on which whistling is only reported. On a measured path it is a
    /// rejection.
    #[arg(long)]
    feedback: Option<PathBuf>,
    /// Makes that path louder, to see what a hand near the ear could do
    #[arg(long, default_value_t = 0.0, allow_negative_numbers = true)]
    feedback_db: f64,
}

impl FeedbackArgs {
    fn load(&self) -> Result<Feedback> {
        Feedback::load(self.feedback.as_deref(), self.feedback_db)
    }
}

#[derive(Args)]
struct GenArgs {
    #[arg(required = true)]
    templates: Vec<PathBuf>,
    /// Which recordings to draw from
    #[arg(long)]
    split: Split,
    /// TOML list of source recordings
    #[arg(long)]
    sources: PathBuf,
    /// Response (SOFA) file for what the ears hear
    #[arg(long)]
    head: PathBuf,
    /// Response (SOFA) file for what the microphones hear. Give the `--head` file again
    /// to put them at the ears.
    #[arg(long)]
    mics: PathBuf,
    /// Where to write the manifests (JSON Lines)
    #[arg(long)]
    out: PathBuf,
    /// Total scenes, shared evenly across templates, instead of each template's
    /// own count
    #[arg(long)]
    count: Option<usize>,
    /// Mirror scenes whose template has the other deaf side
    #[arg(long)]
    deaf_side: Option<Side>,
}

#[derive(Args)]
struct SceneArgs {
    /// Manifests from `crosim gen`
    #[arg(long)]
    scenes: PathBuf,
    /// Where render.py put their audio
    #[arg(long, default_value = "cache/scenes")]
    cache: PathBuf,
    /// Folder for the results, one `<scene hash>.wav` each, in pascals
    #[arg(long)]
    out: PathBuf,
    /// Device delay outside the algorithm, in samples. Scores are only comparable at
    /// the default; other values are for studying the assumption.
    #[arg(long, default_value_t = FIXED_DELAY)]
    device_delay: usize,
}

fn main() -> ExitCode {
    let result = match Cli::parse().command {
        Command::Gate {
            candidate,
            place,
            feedback,
        } => check_candidate(&candidate, &place, &feedback),
        Command::Run {
            candidate,
            place,
            feedback,
            closed_loop,
            scenes,
        } => run_candidate(&candidate, &place, &feedback, closed_loop, &scenes),
        Command::Unaided { scenes } => run_scenes(&scenes, Device::None).map(drop),
        Command::Oracle { scenes, gain_db } => {
            run_scenes(&scenes, Device::IdealMask { gain_db }).map(drop)
        }
        Command::Report {
            runs,
            scenes,
            unaided,
            o1,
            metrics,
            json,
        } => compare(&runs, &scenes, &unaided, o1.as_deref(), &metrics)
            .map(|(scenes, table)| {
                if json {
                    println!("{:#}", report_json(&scenes, &metrics, &table));
                } else {
                    print!("{}", report(&scenes, &metrics, &table));
                }
            })
            .map_err(Failure::Tool),
        Command::Gen(args) => generate(&args).map_err(Failure::Tool),
        Command::Worker => sandbox::worker().map_err(Failure::Tool),
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(Failure::Rejected { gate, detail }) => {
            eprintln!("rejected ({gate}): {detail}");
            REJECTED.into()
        }
        Err(Failure::Tool(e)) => {
            eprintln!("error: {e:#}");
            TOOL_ERROR.into()
        }
    }
}

fn check_candidate(
    candidate: &Path,
    place: &PlaceArgs,
    feedback: &FeedbackArgs,
) -> Result<(), Failure> {
    let passed = check(candidate, place, &feedback.load()?)?;
    report_margin(passed.facts.feedback_margin_db);
    Ok(())
}

fn report_margin(margin_db: f64) {
    match margin_db {
        MOST_MARGIN_DB => println!("no whistling, even if feedback were {margin_db} dB louder"),
        ENOUGH_MARGIN_DB.. => println!("{margin_db:.1} dB of margin to whistling"),
        _ => println!(
            "whistles, by {:.1} dB, if the assumed path is right",
            -margin_db
        ),
    }
}

fn check(
    candidate: &Path,
    place: &PlaceArgs,
    feedback: &Feedback,
) -> Result<gate::Passed, Failure> {
    let program = Program::load(candidate)?;
    let place = match place.sandbox {
        true => Place::Sandbox,
        false => Place::Here,
    };
    let passed = gate::check(&program, place, feedback)?;
    let facts = &passed.facts;
    let delay = match facts.delay {
        Some(samples) => format!("{samples} samples of delay"),
        None => "silent on every probe".into(),
    };
    let Sizes { tables, state } = facts.sizes;
    println!("pass: {delay}, {tables} bytes of tables, {state} bytes of state");
    if let Some(count) = facts.instructions_per_block {
        println!("{count} instructions per block on this computer");
    }
    Ok(passed)
}

fn run_candidate(
    candidate: &Path,
    place: &PlaceArgs,
    feedback: &FeedbackArgs,
    closed_loop: bool,
    args: &SceneArgs,
) -> Result<(), Failure> {
    if closed_loop && args.device_delay != FIXED_DELAY {
        return Err(anyhow!("the closed loop always has the standard device delay").into());
    }
    let feedback = feedback.load()?;
    let gate::Passed {
        candidate,
        mut facts,
    } = check(candidate, place, &feedback)?;
    let measure_delay = facts.delay.is_none();
    let device = Device::Candidate {
        candidate: &candidate,
        measure_delay,
        feedback: &feedback,
        closed_loop,
    };
    let summary = run_scenes(args, device)?;
    if measure_delay {
        facts.delay = summary.delay;
        if let Some(delay) = summary.delay {
            println!("{delay} samples of delay in the scenes");
        }
    }
    facts.feedback_margin_db = facts.feedback_margin_db.min(summary.feedback_margin_db);
    report_margin(facts.feedback_margin_db);
    let mut facts = serde_json::to_value(&facts)?;
    facts["feedback_measured"] = feedback.measured.into();
    facts["mean_gain_db"] = summary.gain_db.into();
    Ok(fs::write(
        args.out.join("run.json"),
        format!("{facts:#}\n"),
    )?)
}

fn run_scenes(args: &SceneArgs, device: Device) -> Result<Summary, Failure> {
    let scenes = load_scenes(&args.scenes, &args.cache)?;
    let summary = run(&scenes, device, args.device_delay, &args.out)?;
    let two = scenes.iter().filter(|s| !s.has_every_microphone()).count();
    if two > 0 && matches!(device, Device::Candidate { .. }) {
        println!("note: {two} scenes have two microphones; the others hear only their own noise");
    }
    println!("{} scenes written to {}", scenes.len(), args.out.display());
    Ok(summary)
}

fn generate(args: &GenArgs) -> Result<()> {
    let templates: Vec<Template> = args
        .templates
        .iter()
        .map(|path| Template::load(path))
        .collect::<Result<_>>()?;
    let mut names = HashSet::new();
    for template in &templates {
        ensure!(
            names.insert(&template.name),
            "two templates are named {}",
            template.name
        );
    }

    let sources = catalog::load(&args.sources)?;
    let hash = |what: &str, path: &Path| -> Result<String> {
        let data = fs::read(path).with_context(|| format!("{what} {}", path.display()))?;
        Ok(sha256_hex(&data))
    };
    let head_sha256 = hash("head", &args.head)?;
    let mics_sha256 = hash("microphones", &args.mics)?;
    let inputs = Inputs {
        split: args.split,
        sources: &sources,
        head_sha256: &head_sha256,
        mics_sha256: &mics_sha256,
        deaf_side: args.deaf_side,
    };

    let mut lines = String::new();
    for (position, template) in templates.iter().enumerate() {
        let count = match args.count {
            Some(total) => scene::share(total, templates.len(), position),
            None => template.count,
        };
        let mut total_draws = 0;
        for index in 0..count {
            let (manifest, draws) = scene::generate(template, index, &inputs)?;
            total_draws += draws;
            lines += &manifest.to_line();
            lines.push('\n');
        }
        // A low share means the scenes lean toward larger rooms and nearer
        // sources than the template asks for.
        println!(
            "{}: {count} scenes, {:.0}% of draws fit",
            template.name,
            100.0 * count as f64 / total_draws.max(1) as f64
        );
    }
    fs::write(&args.out, lines).with_context(|| format!("out {}", args.out.display()))
}

type Scenes = Vec<(String, Manifest)>;
/// Each run's name and its improvement in each scene, for each metric.
type Table = Vec<(String, Vec<Vec<f64>>)>;

fn compare(
    runs: &[PathBuf],
    scenes: &Path,
    unaided: &Path,
    o1: Option<&Path>,
    metrics: &[String],
) -> Result<(Scenes, Table)> {
    let scenes = load_manifests(scenes)?;
    ensure!(!scenes.is_empty(), "there are no scenes");
    let unaided = Scores::load(unaided)?;
    let deltas = |run: &Path| -> Result<Vec<Vec<f64>>> {
        let scores = Scores::load(run)?;
        metrics
            .iter()
            .map(|metric| scores.deltas(&unaided, &scenes, metric))
            .collect::<Result<_>>()
            .with_context(|| format!("run {}", run.display()))
    };

    let mut table = Vec::new();
    for run in runs {
        let name = run.file_name().unwrap_or(run.as_os_str());
        table.push((name.to_string_lossy().into_owned(), deltas(run)?));
    }
    if let Some(run) = o1 {
        let mut best = deltas(run)?;
        for delta in best.iter_mut().flatten() {
            *delta = delta.max(0.0);
        }
        table.push(("O1".into(), best));
    }
    Ok((scenes, table))
}
