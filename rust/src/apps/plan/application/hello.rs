//! `hello`: say hello. It takes no transition, so it changes no plan.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, Done};
use crate::domain::record::Record;
use crate::kit;

pub struct Hello;

impl Command for Hello {
    fn name(&self) -> &'static str {
        "hello"
    }

    fn help(&self) -> &'static str {
        "Say hello."
    }

    fn role(&self) -> Role {
        Role::Plain
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(Arg::new("who").default_value("world"))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        _at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        Exec::Done(Done::new(
            format!("hello {}\n", kit::arg(matches, "who")),
            Data::default(),
        ))
    }
}
