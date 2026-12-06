//! The second sample app: review viewpoints that an AI proposes and a human puts in force.
//!
//! Run it from the project root: the state is kept in the directory `viewpoint`
//! inside the state directory `.agentapp` of the current directory.

pub mod commands;
pub mod machine;
pub mod views;

use anyhow::Result;

use crate::adapter::cli::AppSpec;
use commands::{Checklist, Decide, List, Propose, Revise, Search, Show, Stats};
use machine::Transition;

/// The viewpoint app: its machine and its eleven commands. An error if the
/// declaration does not hold together.
pub fn app() -> Result<AppSpec> {
    AppSpec::new(
        "viewpoint",
        machine::machine(),
        vec![
            Box::new(Propose),
            Box::new(Decide::new("adopt", Transition::Adopt)),
            Box::new(Decide::new("reject", Transition::Reject)),
            Box::new(Revise),
            Box::new(Decide::new("decline", Transition::Decline)),
            Box::new(Decide::new("retire", Transition::Retire)),
            Box::new(Show),
            Box::new(List),
            Box::new(Search),
            Box::new(Checklist),
            Box::new(Stats),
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
