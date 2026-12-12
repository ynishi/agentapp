//! A flow as an app: its machine, and one command per step.
//!
//! `app` is the one place a declaration read at run time becomes the values the
//! framework runs. The machine and the names of the commands are `'static`
//! there, so what was read is kept for the life of the process (a program runs
//! one command and ends).
//!
//! A step's command starts the step's program and says how it ended. Whether
//! the step may be taken, and recording it, are the framework's: a refused step
//! never reaches `execute`, and only a program that ends with 0 is recorded as
//! the transition.

use std::rc::Rc;

use anyhow::{Context, Result, ensure};
use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::cli::{AppSpec, Command};
use crate::adapter::contract::Role;
use crate::app::run::Exec;
use crate::domain::actor::{Actor, ActorKind};
use crate::domain::machine::{Approver, AtSubject, Ids, Machine, Rule};
use crate::domain::outcome::{Data, DataValue, Done, ErrorInfo, FailedRun};
use crate::domain::record::{Record, Scalar};
use crate::flow::models::{ApproverDef, FlowDef, Gate, Program, StepDef, StepKind};
use crate::flow::port::{ScriptCall, ScriptEnd, ScriptRunner};

/// The argument that names the subject a step moves.
const SUBJECT: &str = "subject";

/// The argument that holds what is passed on to the step's program.
const ARGS: &str = "args";

/// The most of a program's output an envelope carries: its last characters.
const TEXT_LIMIT: usize = 20_000;

fn keep(text: &str) -> &'static str {
    Box::leak(text.to_string().into_boxed_str())
}

fn keep_all(texts: &[String]) -> &'static [&'static str] {
    Box::leak(
        texts
            .iter()
            .map(|text| keep(text))
            .collect::<Vec<_>>()
            .into_boxed_slice(),
    )
}

fn approver_of(gate: &Gate) -> Approver {
    match gate.approver() {
        ApproverDef::Kind => Approver::Kind,
        ApproverDef::Named(actor) => Approver::Named(keep(actor)),
        ApproverDef::OtherThan(step) => Approver::OtherThan(keep(step)),
    }
}

/// The machine's rule of a step, if the step changes a state.
fn rule_of(step: &StepDef) -> Option<Rule> {
    let (from, to, gate): (&[String], &String, &Gate) = match step.kind() {
        StepKind::Plain => return None,
        StepKind::Creates { to, gate } => (&[], to, gate),
        StepKind::Moves { from, to, gate } => (from, to, gate),
    };
    let actors: &'static [ActorKind] = Box::leak(gate.actors().to_vec().into_boxed_slice());
    Some(
        Rule::new(keep(step.name()), keep_all(from), keep(to), actors, &[])
            .approved_by(approver_of(gate)),
    )
}

/// The machine of a flow: its states, and a transition for each step that
/// changes a state. `Machine::new` checks what the steps name.
pub fn machine_of(def: &FlowDef) -> Result<&'static Machine> {
    let rules: &'static [Rule] = Box::leak(
        def.steps()
            .iter()
            .filter_map(rule_of)
            .collect::<Vec<_>>()
            .into_boxed_slice(),
    );
    let machine = Machine::new(
        keep_all(def.states()),
        rules,
        Ids::Numbered(keep(def.prefix())),
    )?;
    Ok(Box::leak(Box::new(machine)))
}

/// The command of one step.
pub struct ScriptStep {
    name: &'static str,
    help: &'static str,
    role: Role,
    program: Option<Program>,
    runner: Rc<dyn ScriptRunner>,
}

impl ScriptStep {
    fn data(subject: Option<&str>, end: Option<(&ScriptEnd, bool)>) -> Data {
        let mut pairs: Vec<(&str, DataValue)> = Vec::new();
        if let Some(subject) = subject {
            pairs.push((
                "subject",
                DataValue::Scalar(Scalar::Str(subject.to_string())),
            ));
        }
        if let Some((end, truncated)) = end {
            if let Some(code) = end.code {
                pairs.push(("exit_code", DataValue::Scalar(Scalar::Int(i64::from(code)))));
            }
            pairs.push(("truncated", DataValue::Scalar(Scalar::Bool(truncated))));
        }
        Data::of(pairs)
    }

    fn failed(&self, why: String, data: Data, text: String) -> Exec {
        let error = ErrorInfo::new(
            format!("'{}' failed", self.name),
            why,
            "read text and what the program wrote to stderr, correct the cause and take the step again",
        );
        Exec::Failed(FailedRun::new(error, 1, data, text))
    }
}

/// The last `TEXT_LIMIT` characters of `text`, and whether any were dropped.
fn tail(text: &str) -> (String, bool) {
    let count = text.chars().count();
    if count <= TEXT_LIMIT {
        return (text.to_string(), false);
    }
    (text.chars().skip(count - TEXT_LIMIT).collect(), true)
}

impl Command for ScriptStep {
    fn name(&self) -> &'static str {
        self.name
    }

    fn help(&self) -> &'static str {
        self.help
    }

    fn role(&self) -> Role {
        self.role
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        let command = match self.role.subject_arg() {
            Some(subject) => command.arg(Arg::new(subject).required(true)),
            None => command,
        };
        match self.program {
            Some(_) => command.arg(
                Arg::new(ARGS)
                    .num_args(0..)
                    .trailing_var_arg(true)
                    .allow_hyphen_values(true),
            ),
            None => command,
        }
    }

    fn execute(
        &self,
        matches: &ArgMatches,
        actor: &Actor,
        at: Option<&AtSubject>,
        _records: &[Record],
    ) -> Exec {
        let subject = at.map(|at| at.subject().to_string());
        let Some(program) = &self.program else {
            return Exec::Done(Done::new("", Self::data(subject.as_deref(), None)));
        };
        let args: Vec<String> = matches
            .try_get_many::<String>(ARGS)
            .ok()
            .flatten()
            .map(|given| given.cloned().collect())
            .unwrap_or_default();
        let call = ScriptCall {
            program: program.clone(),
            args,
            step: self.name.to_string(),
            actor: actor.to_string(),
            subject: subject.clone(),
            state: at.and_then(|at| at.state().map(str::to_string)),
        };
        let started = program.words().join(" ");
        let end = match self.runner.run(&call) {
            Ok(end) => end,
            Err(error) => {
                return self.failed(
                    format!("'{started}' could not be started: {error:#}"),
                    Self::data(subject.as_deref(), None),
                    String::new(),
                );
            }
        };
        let (text, truncated) = tail(&end.stdout);
        let data = Self::data(subject.as_deref(), Some((&end, truncated)));
        match end.code {
            Some(0) => Exec::Done(Done::new(text, data)),
            Some(code) => self.failed(
                format!("'{started}' ended with exit code {code}"),
                data,
                text,
            ),
            None => self.failed(format!("'{started}' was ended by a signal"), data, text),
        }
    }
}

/// The app of a flow: an error if the declaration does not hold together.
pub fn app(def: &FlowDef, runner: Rc<dyn ScriptRunner>) -> Result<AppSpec> {
    let machine = machine_of(def)?;
    let mut commands: Vec<Box<dyn Command>> = Vec::new();
    for step in def.steps() {
        // The command line reads `help` as a request for the list of commands,
        // so a step of that name could never be taken.
        ensure!(
            step.name() != "help",
            "a step cannot be named \"help\": that word lists the commands"
        );
        let rule = || {
            machine
                .find(step.name())
                .with_context(|| format!("the step {:?} has no transition", step.name()))
        };
        let role = match step.kind() {
            StepKind::Plain => Role::Plain,
            StepKind::Creates { .. } => Role::Creates(rule()?),
            StepKind::Moves { .. } => Role::Moves {
                rule: rule()?,
                subject_arg: SUBJECT,
            },
        };
        commands.push(Box::new(ScriptStep {
            name: keep(step.name()),
            help: keep(step.help()),
            role,
            program: step.program().cloned(),
            runner: Rc::clone(&runner),
        }));
    }
    AppSpec::new(keep(def.name()), keep(def.summary()), machine, commands)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_long_output_keeps_its_end() {
        assert_eq!(tail("short"), ("short".to_string(), false));
        let long = format!("{}end", "x".repeat(TEXT_LIMIT));
        let (kept, truncated) = tail(&long);
        assert!(truncated);
        assert_eq!(kept.chars().count(), TEXT_LIMIT);
        assert!(kept.ends_with("end"));
    }
}
