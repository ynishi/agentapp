//! The usecases of the plan app: its commands, one per file. A new command goes
//! in a file of its own, with its `mod` line here and its line in `app()` above
//! the marker. Each takes a transition of the plan machine, except `hello`,
//! which takes none.

mod decide;
mod hello;
mod moves;
mod new;

use anyhow::Result;

use crate::adapter::cli::AppSpec;
use crate::apps::plan::models::machine::{self, Transition};
use decide::Decide;
use hello::Hello;
use moves::Move;
use new::New;

/// What the plan app is: the first line of the documentation of the app.
const SUMMARY: &str =
    "The sample app: plans that are proposed, approved by a human, started and finished.";

/// The argument of the commands that move a plan: the plan's id.
const PLAN_ID: &str = "plan_id";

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
            // agentapp:commands (add a command above this line)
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
