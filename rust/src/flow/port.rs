//! What the steps of a flow need from outside: something that starts a program
//! and says how it ended. The implementation is in `adapter`.

use anyhow::Result;

use crate::flow::models::Program;

/// Set for the program of a step, so a flow started from inside one is refused:
/// the ledger lock is held while a step runs, and the inner run would wait for it.
pub const RUNNING_VAR: &str = "AGENTAPP_FLOW_RUNNING";

/// The step a program was started for.
pub const STEP_VAR: &str = "AGENTAPP_FLOW_STEP";

/// The id of the subject a program was started for, if the step has one.
pub const SUBJECT_VAR: &str = "AGENTAPP_FLOW_SUBJECT";

/// The state the subject is in before the step, if it exists already.
pub const STATE_VAR: &str = "AGENTAPP_FLOW_STATE";

/// One start of a step's program.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ScriptCall {
    pub program: Program,
    /// What the caller gave after the step (and its subject), as it was given.
    pub args: Vec<String>,
    pub step: String,
    pub actor: String,
    pub subject: Option<String>,
    pub state: Option<String>,
}

/// How a program ended. `code` is `None` when a signal ended it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ScriptEnd {
    pub code: Option<i32>,
    pub stdout: String,
}

pub trait ScriptRunner {
    /// Start the program and wait for it. An error when it could not be started.
    fn run(&self, call: &ScriptCall) -> Result<ScriptEnd>;
}
