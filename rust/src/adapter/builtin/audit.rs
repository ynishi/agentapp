//! audit: read what the ledger says. `log`, `why <subject>` and `verify`.
//!
//! `verify` is the one command that runs on a broken ledger (R14 exempts it,
//! `Body::Raw`). On a sound ledger it is recorded like any other run. On a
//! broken one it reports which record (or line) is bad, exits 1, and appends
//! nothing: a new record would be glued onto a bad line or extend a bad chain.

use clap::builder::PossibleValuesParser;
use clap::{Arg, ArgMatches, Command as ClapCommand};
use serde_json::Value;

use crate::adapter::builtin::{Builtin, BuiltinContext, Plan};
use crate::adapter::contract::{Role, argument_problem};
use crate::adapter::envelope::data_value;
use crate::adapter::ledger_line::{encode_line, to_stored};
use crate::app::chain::Verification;
use crate::app::run::{Exec, executor, raw_executor};
use crate::domain::audit::{self, VerifyResult};
use crate::domain::outcome::{Data, DataValue, Done, ErrorInfo, FailedRun};
use crate::domain::record::{Record, Scalar};

pub struct Audit;

const ACTIONS: [&str; 3] = ["log", "why", "verify"];

fn int(count: usize) -> DataValue {
    DataValue::Scalar(Scalar::Int(i64::try_from(count).unwrap_or(i64::MAX)))
}

fn text(value: impl Into<String>) -> DataValue {
    DataValue::Scalar(Scalar::Str(value.into()))
}

fn log(records: &[Record], subject: Option<&str>, tail: Option<usize>) -> Exec {
    let chosen = audit::log(records, subject, tail);
    // One line per record, read off its stored form: what the ledger line says.
    let lines: Vec<String> = chosen
        .iter()
        .map(|record| {
            let stored = to_stored(record);
            let invocation = &stored.invocation;
            let mut words = vec![
                stored.seq.to_string(),
                invocation.time.clone(),
                invocation.actor.clone(),
                invocation.command.clone(),
            ];
            words.extend(invocation.args.iter().cloned());
            words.push("->".to_string());
            words.push(stored.status.clone());
            words.join(" ")
        })
        .collect();
    let shown: Vec<DataValue> = chosen
        .iter()
        .map(|record| {
            let line: Value = serde_json::from_str(&encode_line(record))
                .expect("a record is written as one JSON object");
            data_value(&line)
        })
        .collect();
    let data = Data::of([
        ("records", DataValue::List(shown)),
        ("total", int(records.len())),
    ]);
    let text = if lines.is_empty() {
        "no records".to_string()
    } else {
        lines.join("\n")
    };
    Exec::Done(Done::new(text, data))
}

fn why(records: &[Record], subject: &str, current_version: &str) -> Exec {
    let entries = audit::why(records, subject, current_version);
    if entries.is_empty() {
        let error = ErrorInfo::new(
            format!("no history for '{subject}'"),
            "no applied transition names it",
            "run status to list the subjects that exist",
        );
        return Exec::Failed(FailedRun::new(error, 1, Data::default(), ""));
    }
    let lines: Vec<String> = entries
        .iter()
        .map(|entry| {
            let mut line = format!(
                "{} {} {}: {} {} -> {}",
                entry.seq,
                entry.time,
                entry.actor,
                entry.transition,
                entry.from_state.as_deref().unwrap_or("none"),
                entry.to_state
            );
            if entry.version_differs {
                let version: String = entry.app_version.chars().take(12).collect();
                line.push_str(&format!(" (app version {version} differs from now)"));
            }
            line
        })
        .collect();
    let history: Vec<DataValue> = entries
        .iter()
        .map(|entry| {
            DataValue::Map(Data::of([
                ("record", DataValue::Scalar(Scalar::Int(entry.seq as i64))),
                ("actor", text(&entry.actor)),
                ("time", text(&entry.time)),
                ("command", text(&entry.command)),
                ("transition", text(&entry.transition)),
                (
                    "from",
                    entry.from_state.as_ref().map_or(DataValue::Null, text),
                ),
                ("to", text(&entry.to_state)),
                ("app_version", text(&entry.app_version)),
                (
                    "version_differs",
                    DataValue::Scalar(Scalar::Bool(entry.version_differs)),
                ),
            ]))
        })
        .collect();
    let data = Data::of([
        ("subject", text(subject)),
        ("history", DataValue::List(history)),
    ]);
    Exec::Done(Done::new(lines.join("\n"), data))
}

/// Report the chain. The run judged it (`app::run`) and handed the answer over.
fn verify(records: &[Record], verification: &Verification) -> Exec {
    let broken_at = match verification {
        Verification::Sound => None,
        Verification::BrokenAt { seq } => Some(*seq),
    };
    match audit::chain_result(records, broken_at) {
        VerifyResult::Verified { records, head } => {
            let data = Data::of([
                ("records", int(records)),
                ("head", head.map_or(DataValue::Null, text)),
                ("ok", DataValue::Scalar(Scalar::Bool(true))),
            ]);
            Exec::Done(Done::new(format!("chain holds: {records} records"), data))
        }
        VerifyResult::Broken {
            records,
            broken_seq,
        } => {
            let error = ErrorInfo::new(
                format!("the chain breaks at record {broken_seq}"),
                format!("record {broken_seq} does not match its hash or its place in the chain"),
                "repair the ledger from a copy you trust before anything else",
            )
            .with_dont(&["do not delete or edit the ledger to get past this"]);
            let data = Data::of([
                ("records", int(records)),
                (
                    "broken_record",
                    DataValue::Scalar(Scalar::Int(broken_seq as i64)),
                ),
                ("ok", DataValue::Scalar(Scalar::Bool(false))),
            ]);
            Exec::Failed(FailedRun::new(error, 1, data, ""))
        }
    }
}

impl Builtin for Audit {
    fn name(&self) -> &'static str {
        "audit"
    }

    fn help(&self) -> &'static str {
        "Read the ledger: log, why <subject>, verify."
    }

    fn role(&self) -> Role {
        Role::Reads
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
            .arg(
                Arg::new("action")
                    .required(true)
                    .value_parser(PossibleValuesParser::new(ACTIONS))
                    .help("What to read."),
            )
            .arg(Arg::new("target").help("The subject, for why."))
            .arg(
                Arg::new("subject")
                    .long("subject")
                    .help("log: only this subject's transitions."),
            )
            .arg(
                Arg::new("tail")
                    .long("tail")
                    .value_parser(clap::value_parser!(i64))
                    .allow_negative_numbers(true)
                    .help("log: only the last N records."),
            )
    }

    fn plan(&self, context: &BuiltinContext, matches: &ArgMatches) -> Result<Plan, ErrorInfo> {
        let action = matches
            .get_one::<String>("action")
            .cloned()
            .unwrap_or_default();
        let target = matches
            .get_one::<String>("target")
            .cloned()
            .unwrap_or_default();
        let subject = matches.get_one::<String>("subject").cloned();
        let tail = matches.get_one::<i64>("tail").copied();
        if action == "why" && target.is_empty() {
            return Err(argument_problem("audit", "audit why needs a subject"));
        }
        if tail.is_some_and(|tail| tail < 0) {
            return Err(argument_problem("audit", "--tail must not be negative"));
        }
        let tail = tail.map(|tail| usize::try_from(tail).unwrap_or(usize::MAX));
        let app_version = context.app_version.clone();
        Ok(match action.as_str() {
            "verify" => Plan::Raw {
                execute: raw_executor(|_actor, records, verification| {
                    verify(records, verification)
                }),
            },
            "why" => Plan::sound(executor(move |_actor, _at, records| {
                why(records, &target, &app_version)
            })),
            _ => Plan::sound(executor(move |_actor, _at, records| {
                log(records, subject.as_deref(), tail)
            })),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::record::{Effect, Entry, Invocation, Status};

    fn records() -> Vec<Record> {
        let entry = Entry::Call {
            invocation: Invocation::new("ai:bot", "hello", vec!["bob".to_string()], "t", "v"),
            effect: Effect::Unapplied(Status::Ok),
        };
        vec![Record::seal(1, "p".to_string(), entry, "h1".to_string())]
    }

    #[test]
    fn log_writes_one_line_per_record_from_its_stored_form() {
        match log(&records(), None, None) {
            Exec::Done(done) => {
                assert_eq!(done.text(), "1 t ai:bot hello bob -> ok");
                assert_eq!(
                    done.data().pairs().get("total"),
                    Some(&DataValue::Scalar(Scalar::Int(1)))
                );
            }
            other => panic!("expected done, got {other:?}"),
        }
        match log(&records(), None, Some(0)) {
            Exec::Done(done) => assert_eq!(done.text(), "no records"),
            other => panic!("expected done, got {other:?}"),
        }
    }

    #[test]
    fn why_fails_for_a_subject_nothing_names() {
        match why(&records(), "P-1", "v") {
            Exec::Failed(failed) => {
                assert_eq!(failed.error().what(), "no history for 'P-1'");
                assert_eq!(failed.returncode(), 1);
            }
            other => panic!("expected failed, got {other:?}"),
        }
    }

    #[test]
    fn verify_reports_what_the_run_found_of_the_chain() {
        let sound = records();
        match verify(&sound, &Verification::Sound) {
            Exec::Done(done) => {
                assert_eq!(done.text(), "chain holds: 1 records");
                assert_eq!(
                    done.data().pairs().get("head"),
                    Some(&text(sound[0].hash()))
                );
            }
            other => panic!("expected done, got {other:?}"),
        }
        match verify(&sound, &Verification::BrokenAt { seq: 1 }) {
            Exec::Failed(failed) => {
                assert_eq!(failed.error().what(), "the chain breaks at record 1");
                assert_eq!(
                    failed.data().pairs().get("broken_record"),
                    Some(&DataValue::Scalar(Scalar::Int(1)))
                );
            }
            other => panic!("expected failed, got {other:?}"),
        }
        match verify(&[], &Verification::Sound) {
            Exec::Done(done) => {
                assert_eq!(done.data().pairs().get("head"), Some(&DataValue::Null));
            }
            other => panic!("expected done, got {other:?}"),
        }
    }
}
