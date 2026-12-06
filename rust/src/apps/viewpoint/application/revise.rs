//! `revise`: propose a new check for an active viewpoint.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use super::VIEWPOINT_ID;
use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::machine::{CHECK, Transition};
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::Done;
use crate::domain::record::Record;
use crate::kit;

/// Propose a new check for an active viewpoint; the check in force stays until a human adopts it.
pub struct Revise;

impl Command for Revise {
    fn name(&self) -> &'static str {
        "revise"
    }

    fn help(&self) -> &'static str {
        "Propose a new check for an active viewpoint; the current check stays in force until a human adopts it."
    }

    fn role(&self) -> Role {
        Role::Moves {
            rule: Transition::Revise.rule(),
            subject_arg: VIEWPOINT_ID,
        }
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
            .arg(Arg::new(VIEWPOINT_ID).required(true))
            .arg(Arg::new(CHECK).long(CHECK).required(true))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        let data = kit::text_data([
            ("viewpoint", kit::subject_of(at)),
            (CHECK, kit::arg(matches, CHECK)),
        ]);
        Exec::Done(Done::new("", data))
    }
}
