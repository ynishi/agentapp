//! `stats`: how many viewpoints are in each state.

use clap::{ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::models::machine::State;
use crate::apps::viewpoint::models::views::views_of;
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, DataValue, Done};
use crate::domain::record::{Record, Scalar};
use crate::kit;

fn number(count: usize) -> DataValue {
    DataValue::Scalar(Scalar::Int(i64::try_from(count).unwrap_or(i64::MAX)))
}

/// How many viewpoints are in each state, the total and how many cannot be read.
pub struct Stats;

impl Command for Stats {
    fn name(&self) -> &'static str {
        "stats"
    }

    fn help(&self) -> &'static str {
        "Show how many viewpoints are in each state, the total and how many cannot be read."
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
        let mut counts: Vec<(String, usize)> = State::ALL
            .iter()
            .map(|state| (state.as_str().to_string(), 0))
            .collect();
        let mut unreadable = 0;
        for viewpoint in views_of(&kit::subjects(records)) {
            // An unreadable one may be in a state the machine does not have.
            match counts
                .iter_mut()
                .find(|(state, _)| state == viewpoint.state())
            {
                Some((_, count)) => *count += 1,
                None => counts.push((viewpoint.state().to_string(), 1)),
            }
            if viewpoint.readable().is_err() {
                unreadable += 1;
            }
        }
        let total: usize = counts.iter().map(|(_, count)| count).sum();
        let mut lines: String = counts
            .iter()
            .map(|(state, count)| format!("{state}: {count}\n"))
            .collect();
        lines.push_str(&format!("total: {total}\nunreadable: {unreadable}\n"));
        let by_state = Data::of(
            counts
                .iter()
                .map(|(state, count)| (state.as_str(), number(*count))),
        );
        let data = Data::of([
            ("counts", DataValue::Map(by_state)),
            ("total", number(total)),
            ("unreadable", number(unreadable)),
        ]);
        Exec::Done(Done::new(lines, data))
    }
}
