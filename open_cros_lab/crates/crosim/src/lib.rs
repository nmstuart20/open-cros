pub mod build;
pub mod catalog;
pub mod device;
pub mod feedback;
pub mod fitness;
pub mod gate;
pub mod host;
pub mod lint;
pub mod oracle;
pub mod program;
pub mod run;
pub mod sandbox;
pub mod scene;
pub mod template;

mod process;

/// Why a candidate has no result.
#[derive(Debug)]
pub enum Failure {
    /// The candidate broke a rule. `gate` names the rule; `detail` is safe to show
    /// to whoever wrote the candidate.
    Rejected { gate: String, detail: String },
    /// The check itself could not run, so nothing is known about the candidate.
    Tool(anyhow::Error),
}

impl Failure {
    pub fn rejected(gate: impl Into<String>, detail: impl Into<String>) -> Self {
        Self::Rejected {
            gate: gate.into(),
            detail: detail.into(),
        }
    }
}

impl<E: Into<anyhow::Error>> From<E> for Failure {
    fn from(e: E) -> Self {
        Self::Tool(e.into())
    }
}
