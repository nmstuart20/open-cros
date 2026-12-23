use std::{fs, path::PathBuf, process::ExitCode, time::Duration};

use clap::{Parser, Subcommand};
use crosim::{
    build::{BuildError, build},
    lint::lint,
};

const BUILD_TIMEOUT: Duration = Duration::from_secs(60);

/// The candidate broke a rule.
const REJECTED: u8 = 1;
/// The gate itself failed. Clap also uses 2 for bad arguments.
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
}

fn main() -> ExitCode {
    let Command::Gate { candidate } = Cli::parse().command;

    let source = match fs::read_to_string(&candidate) {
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
