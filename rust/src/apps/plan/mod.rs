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

/// What the plan app is: the first line of this module's documentation.
const SUMMARY: &str = "The sample app: plans that are proposed, approved by a human, started and finished.";

/// The plan app: its machine and its seven commands. An error if the
/// declaration does not hold together.
pub fn app() -> Result<AppSpec> {
    AppSpec::new(
        "plan",
        SUMMARY,
        machine::machine(),
        vec![
            Box::new(New),
            Box::new(Move::new(
                "propose",
                Transition::Propose,
                "Put a draft plan up for approval.",
            )),
            Box::new(Decide::new(
                "approve",
                Transition::Approve,
                "Approve a proposed plan (a human decides).",
            )),
            Box::new(Decide::new(
                "reject",
                Transition::Reject,
                "Send a proposed plan back to draft (a human decides).",
            )),
            Box::new(Move::new(
                "start",
                Transition::Start,
                "Start work on an approved plan.",
            )),
            Box::new(Move::new(
                "done",
                Transition::Done,
                "Finish a plan that is being worked on.",
            )),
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
