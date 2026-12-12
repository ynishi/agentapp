//! `list`: the viewpoints with their id, title and state.

use clap::builder::PossibleValuesParser;
use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::machine::State;
use crate::apps::viewpoint::models::views::{Broken, Summary, views_of};
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, DataValue, Done};
use crate::domain::record::{Record, Scalar};
use crate::kit::{self, text};

/// List the viewpoints with their id, title and state.
pub struct List;

impl Command for List {
    fn name(&self) -> &'static str {
        "list"
    }

    fn help(&self) -> &'static str {
        "List the viewpoints with their id, title and state."
    }

    fn role(&self) -> Role {
        Role::Plain
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(
            Arg::new("state")
                .long("state")
                .value_parser(PossibleValuesParser::new(
                    State::ALL.iter().map(|state| state.as_str()),
                ))
                .help("Only viewpoints in this state."),
        )
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        _at: Option<&AtSubject>,
        records: &[Record],
    ) -> Exec {
        let wanted = matches.get_one::<String>("state");
        let mut lines = String::new();
        let mut rows = Vec::new();
        for viewpoint in views_of(&kit::subjects(records)) {
            if wanted.is_some_and(|state| state != viewpoint.state()) {
                continue;
            }
            let row = match viewpoint.readable() {
                Err(Broken {
                    id,
                    state,
                    why,
                    fix,
                }) => {
                    lines.push_str(&format!("{id}\t(unreadable)\t{state}\n"));
                    Data::of([
                        ("id", text(id)),
                        ("state", text(state)),
                        ("why", text(why)),
                        ("fix", text(fix)),
                        ("unreadable", DataValue::Scalar(Scalar::Bool(true))),
                    ])
                }
                Ok(Summary { id, title, state }) => {
                    lines.push_str(&format!("{id}\t{title}\t{state}\n"));
                    Data::of([
                        ("id", text(id)),
                        ("title", text(title)),
                        ("state", text(state)),
                    ])
                }
            };
            rows.push(DataValue::Map(row));
        }
        let data = Data::of([("viewpoints", DataValue::List(rows))]);
        Exec::Done(Done::new(lines, data))
    }
}
