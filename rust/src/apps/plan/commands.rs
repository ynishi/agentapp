//! The commands of the plan app. Each takes a transition of the plan machine,
//! except `hello`, which takes none.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::Command;
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::apps::plan::machine::Transition;
use crate::domain::actor::Actor;
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, DataValue, Done};
use crate::domain::record::{Record, Scalar};

/// The argument of the commands that move a plan: the plan's id.
const PLAN_ID: &str = "plan_id";

fn value(matches: &ArgMatches, id: &str) -> String {
    matches.get_one::<String>(id).cloned().unwrap_or_default()
}

/// The id of the subject the run acts on.
fn subject_of(at: Option<&AtSubject>) -> String {
    at.map_or(String::new(), |at| at.subject().to_string())
}

fn text_data<const N: usize>(pairs: [(&str, String); N]) -> Data {
    Data::of(
        pairs
            .into_iter()
            .map(|(name, text)| (name, DataValue::Scalar(Scalar::Str(text)))),
    )
}

/// Create a plan in draft. The new plan's id is the run's: it reads it from `at`.
pub struct New;

impl Command for New {
    fn name(&self) -> &'static str {
        "new"
    }

    fn help(&self) -> &'static str {
        "Create a plan in draft."
    }

    fn role(&self) -> Role {
        Role::Creates(Transition::New.rule())
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(Arg::new("title").required(true))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        let data = text_data([("subject", subject_of(at)), ("title", value(matches, "title"))]);
        Exec::Done(Done::new("", data))
    }
}

/// A command that moves a plan and takes nothing else: `propose`, `start`, `done`.
pub struct Move {
    name: &'static str,
    transition: Transition,
    help: &'static str,
}

impl Move {
    pub fn new(name: &'static str, transition: Transition, help: &'static str) -> Move {
        Move {
            name,
            transition,
            help,
        }
    }
}

impl Command for Move {
    fn name(&self) -> &'static str {
        self.name
    }

    fn help(&self) -> &'static str {
        self.help
    }

    fn role(&self) -> Role {
        Role::Moves {
            rule: self.transition.rule(),
            subject_arg: PLAN_ID,
        }
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(Arg::new(PLAN_ID).required(true))
    }

    fn execute(
        &self,
        _matches: &ArgMatches,
        _actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        Exec::Done(Done::new("", text_data([("plan", subject_of(at))])))
    }
}

/// A command that moves a plan and gives a reason: `approve`, `reject` (a human decides).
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
            subject_arg: PLAN_ID,
        }
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
            .arg(Arg::new(PLAN_ID).required(true))
            .arg(Arg::new("reason").long("reason").required(true))
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        _actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        let data = text_data([
            ("plan", subject_of(at)),
            ("reason", value(matches, "reason")),
        ]);
        Exec::Done(Done::new("", data))
    }
}

/// Say hello. It takes no transition, so it changes no plan.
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
            format!("hello {}\n", value(matches, "who")),
            Data::default(),
        ))
    }
}
