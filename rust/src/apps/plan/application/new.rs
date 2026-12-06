//! `new`: create a plan in draft.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::plan::models::machine::Transition;
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::Done;
use crate::domain::record::Record;
use crate::kit;

/// Create a plan in draft. The new plan's id is the run's: it reads it from `at`.
pub struct New;

impl Command for New {
    fn name(&self) -> &'static str {
        "new"
    }

    fn help(&self) -> &'static str {
        "Create a plan in draft."
    }

    fn role(&self) -> Role {
        Role::Creates(Transition::New.rule())
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(Arg::new("title").required(true))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        let data = kit::text_data([
            ("subject", kit::subject_of(at)),
            ("title", kit::arg(matches, "title")),
        ]);
        Exec::Done(Done::new("", data))
    }
}
