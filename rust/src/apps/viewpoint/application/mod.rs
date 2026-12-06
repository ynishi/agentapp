//! The usecases of the viewpoint app: its commands, one per file. A new command
//! goes in a file of its own, with its `mod` line here and its line in `app()`
//! above the marker. `propose`, `adopt`, `reject`, `revise`, `decline` and
//! `retire` each take a transition of the viewpoint machine; `show`, `list`,
//! `search`, `checklist` and `stats` take none and only read, through
//! `views::view_of` and `views::in_force`. They do not say so in their role
//! (`Role::Reads` is a promise by an app's author that the guide lists), as the
//! Python viewpoint app does not.

mod checklist;
mod decide;
mod list;
mod propose;
mod revise;
mod search;
mod show;
mod stats;

use anyhow::Result;

use crate::adapter::cli::AppSpec;
use crate::apps::viewpoint::models::machine::{self, Transition};
use checklist::Checklist;
use decide::Decide;
use list::List;
use propose::Propose;
use revise::Revise;
use search::Search;
use show::Show;
use stats::Stats;

/// What the viewpoint app is: the first line of the documentation of the app.
const SUMMARY: &str =
    "The second sample app: review viewpoints that an AI proposes and a human puts in force.";

/// The argument of the commands that move a viewpoint: the viewpoint's id.
const VIEWPOINT_ID: &str = "viewpoint_id";

/// The viewpoint app: its machine and its eleven commands. An error if the
/// declaration does not hold together.
pub fn app() -> Result<AppSpec> {
    AppSpec::new(
        "viewpoint",
        SUMMARY,
        machine::machine(),
        vec![
            Box::new(Propose),
            Box::new(Decide::new(
                "adopt",
                Transition::Adopt,
                "Put a proposed viewpoint, or a revised check, in force (a human decides).",
            )),
            Box::new(Decide::new(
                "reject",
                Transition::Reject,
                "Turn down a proposed viewpoint (a human decides).",
            )),
            Box::new(Revise),
            Box::new(Decide::new(
                "decline",
                Transition::Decline,
                "Drop a revised check and keep the previous one in force (a human decides).",
            )),
            Box::new(Decide::new(
                "retire",
                Transition::Retire,
                "Take an active or revising viewpoint out of force (a human decides).",
            )),
            Box::new(Show),
            Box::new(List),
            Box::new(Search),
            Box::new(Checklist),
            Box::new(Stats),
            // agentapp:commands (add a command above this line)
        ],
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_viewpoint_declaration_holds_together() {
        let app = app().unwrap();
        assert_eq!(app.package(), "viewpoint");
    }
}
