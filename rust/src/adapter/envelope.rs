//! The envelope: the one object a run prints, and the one place its form is decided.
//!
//! The domain hands over an `Outcome` made of domain values. Here it becomes
//! what leaves the process: each next step gets the command that takes it,
//! read off the app's command declarations (clap's `Command`), and the whole
//! is written as one JSON line with its keys sorted.
//!
//! The JSON form is the wire DTOs below. A key that is present only sometimes
//! (`needs`, `flag`, `takes_value`) is a variant of its own, not an omitted
//! key. The domain's names are never the wire's keys: `ErrorInfo` and
//! `StateChange` are each mapped to a DTO of their own.

use clap::Arg;
use serde::Serialize;
use serde_json::{Map, Value};

use crate::adapter::cli::{AppSpec, declared};
use crate::domain::outcome::{
    Data, DataValue, ErrorInfo, NextStep, Outcome, RunResult, StateChange,
};
use crate::domain::record::Scalar;
use crate::domain::verdict::Verdict;

/// A word the caller types as it is is a string; one it must supply is a slot.
#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum WordWire {
    Text(String),
    Slot { slot: String },
}

#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum ParamWire {
    Positional {
        choices: Option<Vec<String>>,
        help: String,
        kind: &'static str,
        name: String,
        required: bool,
    },
    Flagged {
        choices: Option<Vec<String>>,
        flag: String,
        help: String,
        kind: &'static str,
        name: String,
        required: bool,
        takes_value: bool,
    },
}

/// A next step: one the running actor may take (`allowed`), one for another
/// kind of actor, or (`Human`) one only a person may take.
#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum StepWire {
    Plain {
        actor: String,
        allowed: bool,
        argv: Vec<WordWire>,
        command: String,
        effect: String,
        params: Vec<ParamWire>,
        transition: String,
    },
    Human {
        actor: String,
        allowed: bool,
        argv: Vec<WordWire>,
        command: String,
        effect: String,
        needs: &'static str,
        params: Vec<ParamWire>,
        transition: String,
    },
}

#[derive(Debug, Serialize)]
pub struct StateWire {
    #[serde(rename = "from")]
    from_state: Option<String>,
    subject: String,
    #[serde(rename = "to")]
    to_state: String,
}

#[derive(Debug, Serialize)]
pub struct ErrorWire {
    what: String,
    why: String,
    fix: String,
    dont: Vec<String>,
}

/// The one object a run prints.
#[derive(Debug, Serialize)]
pub struct EnvelopeWire {
    actor: String,
    command: String,
    data: Value,
    error: Option<ErrorWire>,
    next: Vec<StepWire>,
    record: Option<u64>,
    state: Option<StateWire>,
    status: &'static str,
    text: String,
}

fn scalar_json(scalar: &Scalar) -> Value {
    match scalar {
        Scalar::Str(text) => Value::String(text.clone()),
        Scalar::Int(number) => Value::from(*number),
        Scalar::Float(number) => {
            serde_json::Number::from_f64(*number).map_or(Value::Null, Value::Number)
        }
        Scalar::Bool(flag) => Value::Bool(*flag),
    }
}

fn data_json(data: &Data) -> Value {
    let map: Map<String, Value> = data
        .pairs()
        .iter()
        .map(|(name, value)| (name.clone(), value_json(value)))
        .collect();
    Value::Object(map)
}

fn value_json(value: &DataValue) -> Value {
    match value {
        DataValue::Scalar(scalar) => scalar_json(scalar),
        DataValue::List(items) => Value::Array(items.iter().map(value_json).collect()),
        DataValue::Map(data) => data_json(data),
    }
}

fn state_wire(change: &StateChange) -> StateWire {
    StateWire {
        from_state: change.from().map(str::to_string),
        subject: change.subject().to_string(),
        to_state: change.to().to_string(),
    }
}

fn error_wire(error: &ErrorInfo) -> ErrorWire {
    ErrorWire {
        what: error.what().to_string(),
        why: error.why().to_string(),
        fix: error.fix().to_string(),
        dont: error.dont().to_vec(),
    }
}

/// The command that takes a step: its name, the subject it is for, the words
/// to type and every argument it accepts.
struct Line {
    name: String,
    subject: Option<String>,
    words: Vec<WordWire>,
    params: Vec<ParamWire>,
}

impl Line {
    /// The short form people read: the name and, when there is one, the subject.
    fn command(&self) -> String {
        match &self.subject {
            None => self.name.clone(),
            Some(subject) => format!("{} {subject}", self.name),
        }
    }
}

fn param_wire(arg: &Arg) -> ParamWire {
    let choices: Vec<String> = arg
        .get_possible_values()
        .iter()
        .map(|value| value.get_name().to_string())
        .collect();
    let choices = if choices.is_empty() { None } else { Some(choices) };
    let help = arg.get_help().map(|help| help.to_string()).unwrap_or_default();
    let name = arg.get_id().as_str().to_string();
    match arg.get_long() {
        None => ParamWire::Positional {
            choices,
            help,
            kind: "positional",
            name,
            required: arg.is_required_set(),
        },
        Some(long) => ParamWire::Flagged {
            choices,
            flag: format!("--{long}"),
            help,
            kind: "option",
            name,
            required: arg.is_required_set(),
            takes_value: arg.get_action().takes_values(),
        },
    }
}

/// The command line that takes `step`: the first command tied to its
/// transition. Its words are the positional arguments in the order they were
/// declared, then the required options; a value that is the subject is the
/// subject, any other is a slot for the caller to fill. A transition no
/// command takes is named as it is, with no words.
fn line_of(step: &NextStep, app: &AppSpec) -> Line {
    let Some(command) = app.command_for(step.transition()) else {
        return Line {
            name: step.transition().to_string(),
            subject: None,
            words: Vec::new(),
            params: Vec::new(),
        };
    };
    let built = declared(command);
    // A command with no subject argument has nowhere to put a subject id.
    let dest = command.role().subject_arg();
    let subject = if dest.is_some() { step.subject() } else { None };
    let value = |arg: &Arg| match subject {
        Some(subject) if dest == Some(arg.get_id().as_str()) => {
            WordWire::Text(subject.to_string())
        }
        _ => WordWire::Slot {
            slot: arg.get_id().as_str().to_string(),
        },
    };
    let given: Vec<&Arg> = built
        .get_arguments()
        .filter(|arg| {
            arg.is_required_set() || (dest == Some(arg.get_id().as_str()) && subject.is_some())
        })
        .collect();
    let mut words: Vec<WordWire> = Vec::new();
    for arg in given.iter().copied().filter(|arg| arg.get_long().is_none()) {
        words.push(value(arg));
    }
    for arg in given.iter().copied() {
        if let Some(long) = arg.get_long() {
            words.push(WordWire::Text(format!("--{long}")));
            if arg.get_action().takes_values() {
                words.push(value(arg));
            }
        }
    }
    Line {
        name: command.name().to_string(),
        subject: subject.map(str::to_string),
        words,
        params: built.get_arguments().map(param_wire).collect(),
    }
}

fn step_wire(step: &NextStep, app: &AppSpec) -> StepWire {
    let line = line_of(step, app);
    let command = line.command();
    let Line {
        name, words, params, ..
    } = line;
    let mut argv = vec![WordWire::Text(name)];
    argv.extend(words);
    let actor = match step.actors() {
        [only] => only.as_str().to_string(),
        _ => "any".to_string(),
    };
    let transition = step.transition().to_string();
    let effect = step.effect().to_string();
    match step.verdict() {
        Verdict::Allowed => StepWire::Plain {
            actor,
            allowed: true,
            argv,
            command,
            effect,
            params,
            transition,
        },
        // A step is listed only when the state fits, so `StateDiffers` is never
        // one; it is written like a step for another kind of actor.
        Verdict::NotForActor(_) | Verdict::StateDiffers(_) => StepWire::Plain {
            actor,
            allowed: false,
            argv,
            command,
            effect,
            params,
            transition,
        },
        Verdict::NeedsHuman(_) => StepWire::Human {
            actor,
            allowed: false,
            argv,
            command,
            effect,
            needs: "human",
            params,
            transition,
        },
    }
}

/// The envelope of an outcome. A kind of result that has no text, data, state
/// change or error writes its empty value (`""`, `{}`, `null`), so the
/// envelope keeps one form whatever the result.
pub fn to_wire(outcome: &Outcome, app: &AppSpec) -> EnvelopeWire {
    let empty = || Value::Object(Map::new());
    let (text, data, state, error) = match outcome.result() {
        RunResult::Ok(done) => (done.text().to_string(), data_json(done.data()), None, None),
        RunResult::Applied(applied) => (
            applied.text().to_string(),
            data_json(applied.data()),
            Some(state_wire(applied.state())),
            None,
        ),
        RunResult::Failed(failed) => (
            failed.text().to_string(),
            data_json(failed.data()),
            None,
            Some(error_wire(failed.error())),
        ),
        RunResult::Refused(refused) => (
            String::new(),
            empty(),
            None,
            Some(error_wire(refused.error())),
        ),
        RunResult::Unusable(error) => (String::new(), empty(), None, Some(error_wire(error))),
    };
    EnvelopeWire {
        actor: outcome.actor().to_string(),
        command: outcome.command().to_string(),
        data,
        error,
        next: outcome.next().iter().map(|step| step_wire(step, app)).collect(),
        record: outcome.record(),
        state,
        status: outcome.result().status().as_str(),
        text,
    }
}

/// R9: the envelope as one deterministic JSON object on one line: keys sorted,
/// no spaces, non-ASCII text as it is.
pub fn dumps(wire: &EnvelopeWire) -> String {
    // A `Value` keeps its keys in order, which sorts every object in it.
    let value = serde_json::to_value(wire).expect("an envelope is always JSON");
    value.to_string()
}
