//! `checklist`: a Markdown checklist of the viewpoints in force.

use clap::{ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::machine::CHECK;
use crate::apps::viewpoint::models::views::{InForce, in_force, views_of};
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, DataValue, Done};
use crate::domain::record::Record;
use crate::kit::{self, text};

/// A Markdown checklist of the viewpoints in force, to paste into a review.
/// Viewpoints that cannot be read are left out and their ids listed.
pub struct Checklist;

impl Command for Checklist {
    fn name(&self) -> &'static str {
        "checklist"
    }

    fn help(&self) -> &'static str {
        "Print a Markdown checklist of the viewpoints in force, to paste into a review. Viewpoints that cannot be read are left out and their ids listed."
    }

    fn role(&self) -> Role {
        Role::Plain
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
    }

    fn execute(
        &self,
        _matches: &ArgMatches,
        _actor: &Actor,
        _at: Option<&AtSubject>,
        records: &[Record],
    ) -> Exec {
        let read = views_of(&kit::subjects(records));
        let mut lines = String::new();
        let mut checks = Vec::new();
        for InForce { id, title, check } in in_force(&read) {
            lines.push_str(&format!("- [ ] {title}: {check}\n"));
            checks.push(DataValue::Map(Data::of([
                ("id", text(id)),
                ("title", text(title)),
                (CHECK, text(check)),
            ])));
        }
        let skipped: Vec<String> = read
            .iter()
            .filter_map(|viewpoint| viewpoint.readable().err())
            .map(|broken| broken.id.to_string())
            .collect();
        if !skipped.is_empty() {
            lines.push_str(&format!("unreadable, left out: {}\n", skipped.join(", ")));
        }
        let data = Data::of([
            ("checks", DataValue::List(checks)),
            (
                "unreadable",
                DataValue::List(skipped.into_iter().map(text).collect()),
            ),
        ]);
        Exec::Done(Done::new(lines, data))
    }
}
