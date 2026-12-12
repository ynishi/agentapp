//! The golden ledger: a file written once by the Python implementation, which every implementation must read, verify and write back byte for byte.

use agentapp::adapter::ledger_line::{Sha256Codec, encode_line, from_line};
use agentapp::app::chain::{self, Verification};
use agentapp::domain::record::{
    Effect, Entry, Fields, Invocation, Record, Scalar, Status, TransitionRef,
};

const GOLDEN: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../conformance/golden/ledger.jsonl"
);

const AI: &str = "ai:bot";
const HUMAN: &str = "human:alice";

fn golden_lines() -> Vec<String> {
    let text = std::fs::read_to_string(GOLDEN).unwrap();
    text.lines().map(str::to_string).collect()
}

fn parsed() -> Vec<Record> {
    golden_lines()
        .iter()
        .map(|line| from_line(line).unwrap())
        .collect()
}

fn args(items: &[&str]) -> Vec<String> {
    items.iter().map(|item| item.to_string()).collect()
}

fn call(actor: &str, command: &str, items: &[&str], time: &str, version: &str) -> Invocation {
    Invocation::new(actor, command, args(items), time, version)
}

/// The entry of each record of the golden file, in order: the same as the
/// `STEPS` the Python golden test builds the file's records from.
fn steps() -> Vec<Entry> {
    vec![
        Entry::Call {
            invocation: call(AI, "new", &["P-1"], "2026-01-01T00:00:00Z", "v1"),
            effect: Effect::Applied(TransitionRef::new(
                "P-1",
                "new",
                None,
                "draft",
                Fields::default(),
            )),
        },
        Entry::Call {
            invocation: call(
                HUMAN,
                "propose",
                &["V-1", "--title", "Café ☕ 見る"],
                "2026-01-01T00:01:00Z",
                "v1",
            ),
            effect: Effect::Applied(TransitionRef::new(
                "V-1",
                "propose",
                None,
                "proposed",
                Fields::of([
                    ("title", Scalar::Str("Café ☕ 見る".to_string())),
                    ("count", Scalar::Int(3)),
                    ("score", Scalar::Float(0.1)),
                    ("big", Scalar::Float(1e20)),
                    ("urgent", Scalar::Bool(true)),
                    ("archived", Scalar::Bool(false)),
                ])
                .unwrap(),
            )),
        },
        Entry::Call {
            invocation: call(AI, "approve", &["P-1"], "2026-01-01T00:02:00Z", "v1"),
            effect: Effect::Unapplied(Status::Refused),
        },
        Entry::AppChanged {
            actor: AI.to_string(),
            time: "2026-01-02T00:00:00Z".to_string(),
            app_version: "v2".to_string(),
            previous_version: "v1".to_string(),
        },
        Entry::Call {
            invocation: call(AI, "propose", &["P-1"], "2026-01-02T00:00:00Z", "v2"),
            effect: Effect::Applied(TransitionRef::new(
                "P-1",
                "propose",
                Some("draft"),
                "proposed",
                Fields::default(),
            )),
        },
        Entry::Call {
            invocation: call(
                HUMAN,
                "revise",
                &["V-1", "--title", "t2"],
                "2026-01-02T00:01:00Z",
                "v2",
            ),
            effect: Effect::Applied(TransitionRef::new(
                "V-1",
                "revise",
                Some("proposed"),
                "proposed",
                Fields::of([("title", Scalar::Str("t2".to_string()))]).unwrap(),
            )),
        },
        Entry::Call {
            invocation: call(AI, "start", &["P-1"], "2026-01-02T00:02:00Z", "v2"),
            effect: Effect::Unapplied(Status::Failed),
        },
        Entry::Call {
            invocation: call(AI, "status", &[], "2026-01-02T00:03:00Z", "v2"),
            effect: Effect::Unapplied(Status::Unusable),
        },
    ]
}

#[test]
fn a_every_line_parses_and_the_chain_holds() {
    let records = parsed();
    assert_eq!(records.len(), 8);
    assert_eq!(chain::verify(&records, &Sha256Codec), Verification::Sound);
}

#[test]
fn b_each_record_is_written_again_as_the_same_line() {
    for (line, record) in golden_lines().iter().zip(parsed()) {
        assert_eq!(&encode_line(&record), line);
    }
}

#[test]
fn c_the_records_built_again_from_the_steps_are_the_parsed_ones() {
    let mut rebuilt: Vec<Record> = Vec::new();
    for entry in steps() {
        let record = chain::append(&rebuilt, entry, &Sha256Codec);
        rebuilt.push(record);
    }
    assert_eq!(rebuilt, parsed());
}
