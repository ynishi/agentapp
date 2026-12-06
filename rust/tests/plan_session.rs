//! The plan session: the first eleven steps of the golden session (`init` to
//! `hello bob`), run through the Rust plan app. Each step's envelope and exit
//! code must be what the Python implementation wrote, and the ledger the steps
//! left must hold.

use std::path::PathBuf;

use agentapp::adapter::actor_setting::SettingActor;
use agentapp::adapter::cli::execute;
use agentapp::adapter::ledger_file::FileLedger;
use agentapp::adapter::ledger_line::{Sha256Codec, from_line};
use agentapp::app::chain::{self, Verification};
use agentapp::app::ports::{Clock, Ports, VersionSource};
use agentapp::apps::plan;
use serde_json::Value;

const GOLDEN: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../conformance/golden/plan_session.json"
);
const ROOT: &str = concat!(env!("CARGO_TARGET_TMPDIR"), "/plan_session");

/// Steps 1 to 11 of the golden session; the later ones need built-in commands
/// this prototype does not have yet.
const STEPS: usize = 11;

struct FixedClock;

impl Clock for FixedClock {
    fn now(&self) -> String {
        "2026-01-01T00:00:00Z".to_string()
    }
}

struct FixedVersion;

impl VersionSource for FixedVersion {
    fn app_version(&self) -> String {
        "test-version".to_string()
    }
}

#[test]
fn the_session_matches_the_golden_and_leaves_a_sound_ledger() {
    let root = PathBuf::from(ROOT);
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(&root).unwrap();
    let golden: Vec<Value> = serde_json::from_str(&std::fs::read_to_string(GOLDEN).unwrap()).unwrap();
    let app = plan::app().unwrap();
    let ledger = FileLedger::under(&root, app.package());
    for (index, step) in golden.iter().take(STEPS).enumerate() {
        let number = index + 1;
        let argv: Vec<String> = step["argv"]
            .as_array()
            .unwrap()
            .iter()
            .map(|word| word.as_str().unwrap().to_string())
            .collect();
        let actor = step["actor"].as_str().unwrap().to_string();
        let actors = SettingActor::new(Some(actor));
        let ports = Ports {
            ledger: &ledger,
            clock: &FixedClock,
            version: &FixedVersion,
            actors: &actors,
            codec: &Sha256Codec,
        };
        let got = execute(&app, &ports, &argv);
        assert!(!got.stdout.contains('\n'), "step {number}: the envelope is one line");
        let envelope: Value = serde_json::from_str(&got.stdout).unwrap();
        assert_eq!(envelope, step["envelope"], "step {number}: {argv:?}");
        assert_eq!(
            i64::from(got.code),
            step["exit_code"].as_i64().unwrap(),
            "step {number}: {argv:?}"
        );
    }
    let ledger = std::fs::read_to_string(root.join(".agentapp").join("plan").join("ledger.jsonl")).unwrap();
    let records: Vec<_> = ledger.lines().map(|line| from_line(line).unwrap()).collect();
    assert_eq!(records.len(), STEPS);
    assert_eq!(chain::verify(&records, &Sha256Codec), Verification::Sound);
}
