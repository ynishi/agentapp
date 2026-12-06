//! A command that moves a viewpoint and gives a reason (a human decides):
//! `adopt`, `reject`, `decline`, `retire`.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use super::VIEWPOINT_ID;
use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::machine::Transition;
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
            subject_arg: VIEWPOINT_ID,
        }
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
            .arg(Arg::new(VIEWPOINT_ID).required(true))
            .arg(Arg::new("reason").long("reason").required(true))
    }

    fn execute(
        &self,
        _matches: &ArgMatches,
        _actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        Exec::Done(Done::new(
            "",
            kit::text_data([("viewpoint", kit::subject_of(at))]),
        ))
    }
}
