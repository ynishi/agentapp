//! `propose`: create a viewpoint in `proposed`.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::machine::{CHECK, TITLE, Transition};
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::Done;
use crate::domain::record::Record;
use crate::kit;

/// Create a viewpoint in `proposed`. The new viewpoint's id is the run's: it reads it from `at`.
pub struct Propose;

impl Command for Propose {
    fn name(&self) -> &'static str {
        "propose"
    }

    fn help(&self) -> &'static str {
        "Propose a review viewpoint (it is not in force until a human adopts it)."
    }

    fn role(&self) -> Role {
        Role::Creates(Transition::Propose.rule())
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
            .arg(Arg::new(TITLE).required(true))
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
            ("subject", kit::subject_of(at)),
            (TITLE, kit::arg(matches, TITLE)),
            (CHECK, kit::arg(matches, CHECK)),
        ]);
        Exec::Done(Done::new("", data))
    }
}
