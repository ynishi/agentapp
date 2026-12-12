//! `show`: one viewpoint, read from the ledger.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use super::VIEWPOINT_ID;
use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::views::{Broken, views_of};
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, Done};
use crate::domain::record::Record;
use crate::kit;

/// Show one viewpoint: its title, state, the check in force and any check proposed.
pub struct Show;

impl Command for Show {
    fn name(&self) -> &'static str {
        "show"
    }

    fn help(&self) -> &'static str {
        "Show one viewpoint: its title, state, the check in force and any check proposed."
    }

    fn role(&self) -> Role {
        Role::Plain
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(Arg::new(VIEWPOINT_ID).required(true))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        _at: Option<&AtSubject>,
        records: &[Record],
    ) -> Exec {
        let wanted = kit::arg(matches, VIEWPOINT_ID);
        let read = views_of(&kit::subjects(records));
        let Some(found) = read.iter().find(|viewpoint| viewpoint.id() == wanted) else {
            return kit::failed("show", format!("no viewpoint named '{wanted}'"));
        };
        if let Err(broken) = found.readable() {
            let Broken { id, why, fix, .. } = broken;
            return kit::failed("show", format!("{id} cannot be read: {why}. {fix}."));
        }
        let values = found.named_values();
        let lines: String = values
            .iter()
            .map(|(name, value)| format!("{name}: {value}\n"))
            .collect();
        let data = Data::of(
            values
                .into_iter()
                .map(|(name, value)| (name, kit::text(value))),
        );
        Exec::Done(Done::new(lines, data))
    }
}
