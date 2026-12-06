//! A command that moves a plan and gives a reason: `approve`, `reject` (a human decides).

use clap::{Arg, ArgMatches, Command as ClapCommand};

use super::PLAN_ID;
use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::plan::models::machine::Transition;
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::Done;
use crate::domain::record::Record;
use crate::kit;

pub struct Decide {
    name: &'static str,
    transition: Transition,
    help: &'static str,
}

impl Decide {
    pub fn new(name: &'static str, transition: Transition, help: &'static str) -> Decide {
        Decide {
            name,
            transition,
            help,
        }
    }
}

impl Command for Decide {
    fn name(&self) -> &'static str {
        self.name
    }

    fn help(&self) -> &'static str {
        self.help
    }

    fn role(&self) -> Role {
        Role::Moves {
            rule: self.transition.rule(),
            subject_arg: PLAN_ID,
        }
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
            .arg(Arg::new(PLAN_ID).required(true))
            .arg(Arg::new("reason").long("reason").required(true))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        let data = kit::text_data([
            ("plan", kit::subject_of(at)),
            ("reason", kit::arg(matches, "reason")),
        ]);
        Exec::Done(Done::new("", data))
    }
}
