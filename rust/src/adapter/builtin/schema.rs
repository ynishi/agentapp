//! schema: the JSON Schema of the envelope, and each command's arguments.
//!
//! The envelope schema is not written by hand. It is inferred from what
//! `to_wire` produces for sample outcomes (`schema_samples`): each kind of
//! result, an ok run that created a subject (so `state.from` may be null), and
//! every field set away from its default at least once. A key present in all
//! samples is required, the types seen are the types allowed, and the status
//! enum comes from `Status`. Adding a field to the envelope therefore shows up
//! here without a change. The only fixed choices are that `data` is any object
//! and that `status` is one of the `Status` values.
//!
//! The samples go through a sample command (`sample_specs`) and a sample
//! launch, so that every form a step can take (a slot, a subject word, a
//! positional and an option param, a hand-off line) is in the schema.
//!
//! The schema uses only `type`, `required`, `properties`, `enum` and `items`.

use clap::ArgMatches;
use serde_json::{Map, Value, json};

use crate::adapter::builtin::{Builtin, BuiltinContext, Plan};
use crate::adapter::contract::{ArgumentSpec, CommandSpec, Launch, Role};
use crate::adapter::envelope::{data_of, to_json, to_wire};
use crate::app::run::{Exec, executor};
use crate::domain::actor::ActorKind;
use crate::domain::machine::Rule;
use crate::domain::outcome::{
    AppliedRun, Data, DataValue, Done, ErrorInfo, FailedRun, NextStep, Outcome, RefusedRun,
    RunResult, StateChange,
};
use crate::domain::record::{Scalar, Status};
use crate::domain::verdict::Verdict;

pub struct Schema;

const JSON_SCHEMA: &str = "https://json-schema.org/draft/2020-12/schema";

const STATUSES: [Status; 4] = [
    Status::Ok,
    Status::Refused,
    Status::Failed,
    Status::Unusable,
];

fn sample_data() -> Data {
    Data::of([("k", DataValue::Scalar(Scalar::Int(1)))])
}

/// Sample outcomes: each kind of result, and each field away from its default once.
///
/// An ok run bare and one with text and data; a run that applied a transition
/// and created a subject (`from` is null), and one with text, data, a state
/// change, next steps (one with a hand-off) and a record; then a refused run
/// with `dont` entries, a failed run with its own returncode, data and text,
/// and an unusable run.
fn schema_samples() -> Vec<Outcome> {
    let open_step = NextStep::new(
        "t",
        Some("s"),
        vec![ActorKind::Ai],
        "a -> b",
        Verdict::Allowed,
    );
    let gated = NextStep::new(
        "t",
        None,
        vec![ActorKind::Human],
        "a -> b",
        Verdict::NeedsHuman("'t' needs a human decision".to_string()),
    );
    let error = || ErrorInfo::new("what", "why", "fix");
    let outcome = |result: RunResult, next: Vec<NextStep>, record: Option<u64>| {
        Outcome::new("c", "ai:a", result, next, record)
    };
    vec![
        outcome(RunResult::Ok(Done::default()), Vec::new(), None),
        outcome(
            RunResult::Ok(Done::new("text", sample_data())),
            Vec::new(),
            None,
        ),
        outcome(
            RunResult::Applied(AppliedRun::new(
                Done::default(),
                StateChange::new("s", None, "b"),
            )),
            Vec::new(),
            None,
        ),
        outcome(
            RunResult::Applied(AppliedRun::new(
                Done::new("text", sample_data()),
                StateChange::new("s", Some("a"), "b"),
            )),
            vec![open_step, gated],
            Some(1),
        ),
        outcome(
            RunResult::Refused(RefusedRun::new(error().with_dont(&["dont"]))),
            Vec::new(),
            None,
        ),
        outcome(
            RunResult::Failed(FailedRun::new(error(), 3, sample_data(), "text")),
            Vec::new(),
            None,
        ),
        outcome(RunResult::Unusable(error()), Vec::new(), None),
    ]
}

fn sample_argument(dest: &str, flag: Option<&str>, required: bool, help: &str) -> ArgumentSpec {
    ArgumentSpec {
        dest: dest.to_string(),
        flag: flag.map(str::to_string),
        required,
        help: help.to_string(),
        takes_value: true,
        choices: None,
    }
}

/// A command for the sample steps: a subject, a required option, and two optional ones.
fn sample_specs() -> Vec<CommandSpec> {
    static RULE: Rule = Rule::new("t", &["a"], "b", &[ActorKind::Ai], &[]);
    let mode = ArgumentSpec {
        choices: Some(vec!["fast".to_string(), "slow".to_string()]),
        ..sample_argument("mode", Some("--mode"), false, "how")
    };
    let force = ArgumentSpec {
        takes_value: false,
        ..sample_argument("force", Some("--force"), false, "skip checks")
    };
    vec![CommandSpec {
        name: "c".to_string(),
        help: "a sample".to_string(),
        arguments: vec![
            sample_argument("plan_id", None, true, "the plan"),
            sample_argument("reason", Some("--reason"), true, "why"),
            mode,
            force,
        ],
        role: Role::Moves {
            rule: &RULE,
            subject_arg: "plan_id",
        },
    }]
}

fn sample_launch() -> Launch {
    Launch::Launched {
        program: vec!["/sample/app".to_string()],
        root: "/sample".into(),
    }
}

fn type_of(value: &Value) -> &'static str {
    match value {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(number) if number.is_i64() || number.is_u64() => "integer",
        Value::Number(_) => "number",
        Value::String(_) => "string",
        Value::Array(_) => "array",
        Value::Object(_) => "object",
    }
}

/// The schema that fits every value in `values` (type, properties, required, items).
fn infer(values: &[&Value]) -> Value {
    // "null" last: ["object", "null"].
    let mut types: Vec<&str> = values.iter().map(|value| type_of(value)).collect();
    types.sort_by_key(|name| (*name == "null", *name));
    types.dedup();
    let mut schema = Map::new();
    let type_value = if types.len() == 1 {
        json!(types[0])
    } else {
        json!(types)
    };
    schema.insert("type".to_string(), type_value);
    let objects: Vec<&Map<String, Value>> = values
        .iter()
        .filter_map(|value| value.as_object())
        .collect();
    if !objects.is_empty() {
        let mut keys: Vec<&String> = objects.iter().flat_map(|object| object.keys()).collect();
        keys.sort();
        keys.dedup();
        let mut properties = Map::new();
        let mut required: Vec<&String> = Vec::new();
        for key in keys {
            let found: Vec<&Value> = objects
                .iter()
                .filter_map(|object| object.get(key))
                .collect();
            if found.len() == objects.len() {
                required.push(key);
            }
            properties.insert(key.clone(), infer(&found));
        }
        schema.insert("properties".to_string(), Value::Object(properties));
        schema.insert("required".to_string(), json!(required));
    }
    let items: Vec<&Value> = values
        .iter()
        .filter_map(|value| value.as_array())
        .flatten()
        .collect();
    if !items.is_empty() {
        schema.insert("items".to_string(), infer(&items));
    }
    Value::Object(schema)
}

/// The JSON Schema of the one object a run prints.
fn envelope_schema() -> Value {
    let (specs, launch) = (sample_specs(), sample_launch());
    let samples: Vec<Value> = schema_samples()
        .iter()
        .map(|outcome| to_json(&to_wire(outcome, &specs, &launch)))
        .collect();
    let mut schema = infer(&samples.iter().collect::<Vec<_>>());
    schema["$schema"] = json!(JSON_SCHEMA);
    schema["title"] = json!("agentapp envelope");
    schema["properties"]["status"] = json!({
        "type": "string",
        "enum": STATUSES.iter().map(|status| status.as_str()).collect::<Vec<_>>(),
    });
    schema["properties"]["data"] = json!({"type": "object"});
    schema
}

/// What a command takes: its help, the transition it takes, the argument that
/// holds the subject, and each argument.
fn arguments_wire(spec: &CommandSpec) -> Value {
    let arguments: Vec<Value> = spec
        .arguments
        .iter()
        .map(|arg| {
            json!({
                "name": arg.dest,
                "flags": arg.flag.iter().collect::<Vec<_>>(),
                "required": arg.required,
                "help": arg.help,
            })
        })
        .collect();
    json!({
        "help": spec.help,
        "transition": spec.transition(),
        "subject_argument": spec.subject_dest(),
        "arguments": arguments,
    })
}

fn by_name(specs: &[CommandSpec]) -> Value {
    let mut sorted: Vec<&CommandSpec> = specs.iter().collect();
    sorted.sort_by(|a, b| a.name.cmp(&b.name));
    Value::Object(
        sorted
            .into_iter()
            .map(|spec| (spec.name.clone(), arguments_wire(spec)))
            .collect(),
    )
}

impl Builtin for Schema {
    fn name(&self) -> &'static str {
        "schema"
    }

    fn help(&self) -> &'static str {
        "Show the JSON Schema of the envelope and the arguments of each command."
    }

    fn role(&self) -> Role {
        Role::Reads
    }

    fn plan(&self, context: &BuiltinContext, _matches: &ArgMatches) -> Result<Plan, ErrorInfo> {
        let (commands, builtins) = (context.specs.len(), context.builtin_specs.len());
        let wire = json!({
            "envelope": envelope_schema(),
            "commands": by_name(&context.specs),
            "builtins": by_name(&context.builtin_specs),
        });
        let execute = executor(move |_actor, _at, _records| {
            Exec::Done(Done::new(
                format!("envelope schema; {commands} app commands, {builtins} built-in"),
                data_of(&wire),
            ))
        });
        Ok(Plan::sound(execute))
    }
}
