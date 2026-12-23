use std::{
    collections::HashSet,
    fs,
    path::{Path, PathBuf},
    process::ExitCode,
    time::Duration,
};

use anyhow::{Context, Result, ensure};
use clap::{Args, Parser, Subcommand};
use crosim::{
    build::{BuildError, build},
    catalog::{self, Split, sha256_hex},
    lint::lint,
    scene::{self, Inputs},
    template::{Side, Template},
};

const BUILD_TIMEOUT: Duration = Duration::from_secs(60);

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
    /// Check a candidate's source, then compile it. Exits 0 on pass, 1 if the
    /// candidate is rejected and 2 if the check could not run.
    ///
    /// Not a sandbox: this never runs the candidate, but does compile it.
    Gate { candidate: PathBuf },
    /// Expand templates into scene manifests, one line of JSON each. The hash of
    /// a scene is the SHA-256 of its line.
    Gen(GenArgs),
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
    /// Head-response (SOFA) file the renderer will use
    #[arg(long)]
    head: PathBuf,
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

fn main() -> ExitCode {
    match Cli::parse().command {
        Command::Gate { candidate } => gate(&candidate),
        Command::Gen(args) => match generate(&args) {
            Ok(()) => ExitCode::SUCCESS,
            Err(e) => {
                eprintln!("error: {e:#}");
                TOOL_ERROR.into()
            }
        },
    }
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
    let head = fs::read(&args.head).with_context(|| format!("head {}", args.head.display()))?;
    let head_sha256 = sha256_hex(&head);
    let inputs = Inputs {
        split: args.split,
        sources: &sources,
        head_sha256: &head_sha256,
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

fn gate(candidate: &Path) -> ExitCode {
    let source = match fs::read_to_string(candidate) {
        Ok(source) => source,
        Err(e) => {
            eprintln!("error: cannot read {}: {e}", candidate.display());
            return TOOL_ERROR.into();
        }
    };

    let violations = lint(&source);
    if !violations.is_empty() {
        for violation in violations {
            eprintln!("rejected (lint): {violation}");
        }
        return REJECTED.into();
    }

    match build(&source, BUILD_TIMEOUT) {
        Ok(()) => {
            println!("pass");
            ExitCode::SUCCESS
        }
        Err(BuildError::Rejected(log)) => {
            eprintln!("rejected (build):\n{log}");
            REJECTED.into()
        }
        Err(BuildError::TimedOut(limit)) => {
            eprintln!("rejected (build): did not finish in {limit:?}");
            REJECTED.into()
        }
        Err(BuildError::Tool(e)) => {
            eprintln!("error: cannot build: {e}");
            TOOL_ERROR.into()
        }
    }
}
