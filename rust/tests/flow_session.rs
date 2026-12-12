//! A session of the sample flow (`examples/flow-release`): its scripts are
//! started for real. A step that is not allowed is refused before its script
//! starts, a script that fails leaves the state where it was, and every run is
//! recorded.

mod common;

use std::path::{Path, PathBuf};
use std::rc::Rc;

use agentapp::app::chain::Verification;
use agentapp::flow::adapter::flow_file;
use agentapp::flow::adapter::process::ProcessRunner;
use agentapp::flow::application;
use common::Session;
use serde_json::{Value, json};

const SAMPLE: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/examples/flow-release");

fn session(name: &str) -> Session {
    let loaded = flow_file::read(&Path::new(SAMPLE).join("flow.toml")).unwrap();
    let runner = Rc::new(ProcessRunner::new(PathBuf::from(SAMPLE)));
    let session = Session::new(application::app(&loaded.def, runner).unwrap(), name);
    session.start_empty();
    session
}

fn run(session: &Session, actor: &str, argv: &[&str]) -> (Value, i32) {
    let argv: Vec<String> = argv.iter().map(|word| word.to_string()).collect();
    session.run(actor, &argv)
}

#[test]
fn the_steps_run_their_scripts_in_the_order_the_flow_allows() {
    let session = session("flow_session");

    // A creating step: the framework numbers the subject, and the script reads it.
    let (made, code) = run(&session, "ai:bot", &["draft", "1.2.0"]);
    assert_eq!(code, 0);
    assert_eq!(
        made["state"],
        json!({"from": null, "subject": "R-1", "to": "drafted"})
    );
    assert_eq!(made["text"], "drafted R-1: version 1.2.0 (by ai:bot)\n");
    assert_eq!(made["data"]["exit_code"], 0);

    // A step that is not allowed in this state: refused, and its script did not start.
    let (early, code) = run(&session, "ai:bot", &["publish", "R-1"]);
    assert_eq!((early["status"].as_str(), code), (Some("refused"), 1));
    assert_eq!(early["text"], "");
    assert_eq!(early["next"][0]["command"], "build R-1");

    // A script that fails: a failed run, and the state stays.
    let (broken, code) = run(&session, "ai:bot", &["build", "R-1", "docs"]);
    assert_eq!((broken["status"].as_str(), code), (Some("failed"), 1));
    assert_eq!(broken["state"], Value::Null);
    assert_eq!(broken["data"]["exit_code"], 3);
    assert_eq!(broken["text"], "unknown target: docs\n");

    let (built, code) = run(&session, "ai:bot", &["build", "R-1"]);
    assert_eq!(code, 0);
    assert_eq!(built["text"], "built R-1 (it was drafted)\n");

    // A step only a person may take, with no script: it is only recorded.
    let (refused, code) = run(&session, "ai:bot", &["approve", "R-1"]);
    assert_eq!((refused["status"].as_str(), code), (Some("refused"), 1));
    let (approved, code) = run(&session, "human:alice", &["approve", "R-1"]);
    assert_eq!(code, 0);
    assert_eq!(approved["state"]["to"], "approved");

    let (published, code) = run(&session, "ai:bot", &["publish", "R-1"]);
    assert_eq!(code, 0);
    assert_eq!(published["text"], "published R-1\n");

    // A step with no state: its script runs, and the run is recorded.
    let (lint, code) = run(&session, "ai:bot", &["lint"]);
    assert_eq!(code, 0);
    assert_eq!(lint["state"], Value::Null);
    assert_eq!(lint["text"], "the scripts parse\n");

    assert_eq!(session.records(), (8, Verification::Sound));
}

#[test]
fn a_program_that_cannot_be_started_is_a_failed_run() {
    let text = "name = \"broken\"\nids = \"B\"\nstates = [\"made\"]\n\
                [[step]]\nname = \"make\"\nto = \"made\"\nby = [\"ai\"]\nrun = \"scripts/absent.sh\"\n";
    let def = flow_file::parse(text).unwrap();
    let runner = Rc::new(ProcessRunner::new(PathBuf::from(SAMPLE)));
    let session = Session::new(application::app(&def, runner).unwrap(), "flow_absent");
    session.start_empty();
    let (failed, code) = run(&session, "ai:bot", &["make"]);
    assert_eq!((failed["status"].as_str(), code), (Some("failed"), 1));
    assert_eq!(failed["state"], Value::Null);
    let (status, _) = run(&session, "ai:bot", &["status"]);
    assert_eq!(status["text"], "no subjects yet");
}

#[test]
fn a_step_named_help_is_refused_when_the_app_is_built() {
    let text = "name = \"broken\"\nids = \"B\"\nstates = [\"made\"]\n\
                [[step]]\nname = \"help\"\nto = \"made\"\nby = [\"ai\"]\n";
    let def = flow_file::parse(text).unwrap();
    let runner = Rc::new(ProcessRunner::new(PathBuf::from(SAMPLE)));
    assert!(application::app(&def, runner).is_err());
}

#[test]
fn a_step_that_names_a_state_the_flow_lacks_is_refused_when_the_app_is_built() {
    let text = "name = \"broken\"\nids = \"B\"\nstates = [\"made\"]\n\
                [[step]]\nname = \"make\"\nto = \"finished\"\nby = [\"ai\"]\n";
    let def = flow_file::parse(text).unwrap();
    let runner = Rc::new(ProcessRunner::new(PathBuf::from(SAMPLE)));
    assert!(application::app(&def, runner).is_err());
}
