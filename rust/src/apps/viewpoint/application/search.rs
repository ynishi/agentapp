//! `search`: the viewpoints whose title or check contains a text.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::views::{Summary, views_of};
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, DataValue, Done};
use crate::domain::record::Record;
use crate::kit::{self, text};

/// Find the viewpoints whose title or check contains the text (any case).
/// Viewpoints that cannot be read are not searched and their ids listed.
pub struct Search;

impl Command for Search {
    fn name(&self) -> &'static str {
        "search"
    }

    fn help(&self) -> &'static str {
        "Find the viewpoints whose title or check contains the text (any case). Viewpoints that cannot be read are not searched and their ids listed."
    }

    fn role(&self) -> Role {
        Role::Plain
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(Arg::new("text").required(true))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        _at: Option<&AtSubject>,
        records: &[Record],
    ) -> Exec {
        let needle = kit::arg(matches, "text").to_lowercase();
        let mut lines = String::new();
        let mut found = Vec::new();
        let mut skipped: Vec<String> = Vec::new();
        for viewpoint in views_of(&kit::subjects(records)) {
            let Ok(Summary { id, title, state }) = viewpoint.readable() else {
                skipped.push(viewpoint.id().to_string());
                continue;
            };
            if viewpoint
                .says()
                .iter()
                .any(|said| said.to_lowercase().contains(&needle))
            {
                lines.push_str(&format!("{id}\t{title}\t{state}\n"));
                found.push(DataValue::Map(Data::of([
                    ("id", text(id)),
                    ("title", text(title)),
                    ("state", text(state)),
                ])));
            }
        }
        if !skipped.is_empty() {
            lines.push_str(&format!(
                "unreadable, not searched: {}\n",
                skipped.join(", ")
            ));
        }
        let data = Data::of([
            ("viewpoints", DataValue::List(found)),
            (
                "unreadable",
                DataValue::List(skipped.into_iter().map(text).collect()),
            ),
        ]);
        Exec::Done(Done::new(lines, data))
    }
}
