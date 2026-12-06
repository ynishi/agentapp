//! The sample app: plans that are proposed, approved by a human, started and finished.
//!
//! Run it from the project root: the state is kept in the directory `plan`
//! inside the state directory `.agentapp` of the current directory.

pub mod commands;
pub mod machine;

use anyhow::Result;

use crate::adapter::cli::AppSpec;
use commands::{Decide, Hello, Move, New};
use machine::Transition;

/// The plan app: its machine and its seven commands. An error if the
/// declaration does not hold together.
pub fn app() -> Result<AppSpec> {
    AppSpec::new(
        "plan",
        machine::machine(),
        vec![
            Box::new(New),
            Box::new(Move::new("propose", Transition::Propose)),
            Box::new(Decide::new("approve", Transition::Approve)),
            Box::new(Decide::new("reject", Transition::Reject)),
            Box::new(Move::new("start", Transition::Start)),
            Box::new(Move::new("done", Transition::Done)),
            Box::new(Hello),
        ],
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_plan_declaration_holds_together() {
        let app = app().unwrap();
        assert_eq!(app.package(), "plan");
    }
}
