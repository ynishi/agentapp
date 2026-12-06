//! The commands of the viewpoint app. `propose`, `adopt`, `reject`, `revise`,
//! `decline` and `retire` each take a transition of the viewpoint machine;
//! `show`, `list`, `search`, `checklist` and `stats` take none and only read,
//! through `views::view_of` and `views::in_force`. They do not say so in their
//! role (`Role::Reads` is a promise by an app's author that the guide lists),
//! as the Python viewpoint app does not.

use clap::builder::PossibleValuesParser;
use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::viewpoint::machine::{CHECK, State, TITLE, Transition};
use crate::apps::viewpoint::views::{Broken, InForce, Summary, Viewpoint, in_force, view_of};
use crate::domain::actor::Actor;
use crate::domain::fold::project;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, DataValue, Done, ErrorInfo, FailedRun};
use crate::domain::record::{Record, Scalar};

/// The argument of the commands that move a viewpoint: the viewpoint's id.
const VIEWPOINT_ID: &str = "viewpoint_id";

fn value(matches: &ArgMatches, id: &str) -> String {
    matches.get_one::<String>(id).cloned().unwrap_or_default()
}

/// The id of the subject the run acts on.
fn subject_of(at: Option<&AtSubject>) -> String {
    at.map_or(String::new(), |at| at.subject().to_string())
}

fn text(value: impl Into<String>) -> DataValue {
    DataValue::Scalar(Scalar::Str(value.into()))
}

fn number(count: usize) -> DataValue {
    DataValue::Scalar(Scalar::Int(i64::try_from(count).unwrap_or(i64::MAX)))
}

fn text_data<const N: usize>(pairs: [(&str, String); N]) -> Data {
    Data::of(pairs.into_iter().map(|(name, value)| (name, text(value))))
}

/// Every subject of the ledger as a viewpoint, in order of first appearance.
fn viewpoints_of(records: &[Record]) -> Vec<Viewpoint> {
    project(records).iter().map(view_of).collect()
}

/// A command that stopped on purpose: it asks for exit code 1, and says what is
/// wrong in the words every implementation uses for it.
fn failed(command: &str, what: String) -> Exec {
    let error = ErrorInfo::new(
        what,
        format!("'{command}' raised CommandError"),
        "read what and correct the input or the state it names",
    );
    Exec::Failed(FailedRun::new(error, 1, Data::default(), ""))
}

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
        let data = text_data([
            ("subject", subject_of(at)),
            (TITLE, value(matches, TITLE)),
            (CHECK, value(matches, CHECK)),
        ]);
        Exec::Done(Done::new("", data))
    }
}

/// A command that moves a viewpoint and gives a reason (a human decides):
/// `adopt`, `reject`, `decline`, `retire`.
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
        Exec::Done(Done::new("", text_data([("viewpoint", subject_of(at))])))
    }
}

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
        let data = text_data([
            ("viewpoint", subject_of(at)),
            (CHECK, value(matches, CHECK)),
        ]);
        Exec::Done(Done::new("", data))
    }
}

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
        let wanted = value(matches, VIEWPOINT_ID);
        let read = viewpoints_of(records);
        let Some(found) = read.iter().find(|viewpoint| viewpoint.id() == wanted) else {
            return failed("show", format!("no viewpoint named '{wanted}'"));
        };
        if let Err(broken) = found.readable() {
            let Broken { id, why, fix, .. } = broken;
            return failed("show", format!("{id} cannot be read: {why}. {fix}."));
        }
        let values = found.named_values();
        let lines: String = values
            .iter()
            .map(|(name, value)| format!("{name}: {value}\n"))
            .collect();
        let data = Data::of(values.into_iter().map(|(name, value)| (name, text(value))));
        Exec::Done(Done::new(lines, data))
    }
}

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
        for viewpoint in viewpoints_of(records) {
            if wanted.is_some_and(|state| state != viewpoint.state()) {
                continue;
            }
            let row = match viewpoint.readable() {
                Err(Broken { id, state, why, fix }) => {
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
        let needle = value(matches, "text").to_lowercase();
        let mut lines = String::new();
        let mut found = Vec::new();
        let mut skipped: Vec<String> = Vec::new();
        for viewpoint in viewpoints_of(records) {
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
            lines.push_str(&format!("unreadable, not searched: {}\n", skipped.join(", ")));
        }
        let data = Data::of([
            ("viewpoints", DataValue::List(found)),
            ("unreadable", DataValue::List(skipped.into_iter().map(text).collect())),
        ]);
        Exec::Done(Done::new(lines, data))
    }
}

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
        let read = viewpoints_of(records);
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
            ("unreadable", DataValue::List(skipped.into_iter().map(text).collect())),
        ]);
        Exec::Done(Done::new(lines, data))
    }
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
        for viewpoint in viewpoints_of(records) {
            // An unreadable one may be in a state the machine does not have.
            match counts.iter_mut().find(|(state, _)| state == viewpoint.state()) {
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
