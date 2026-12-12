//! What the integration tests share: the fixed clock and version the goldens
//! were written under, a session of runs against a ledger file, the launch the
//! goldens use where a line depends on where the app was started, and the
//! reading of a golden file.

#![allow(dead_code)]

use std::path::{Path, PathBuf};

use agentapp::adapter::actor_setting::SettingActor;
use agentapp::adapter::cli::{AppSpec, execute};
use agentapp::adapter::contract::Launch;
use agentapp::adapter::ledger_file::FileLedger;
use agentapp::adapter::ledger_line::{Sha256Codec, from_line};
use agentapp::app::chain::{self, Verification};
use agentapp::app::ports::{Clock, LedgerStore, Ports, VersionSource};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

const GOLDEN_DIR: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../conformance/golden");
const SESSIONS: &str = env!("CARGO_TARGET_TMPDIR");

pub struct FixedClock;

impl Clock for FixedClock {
    fn now(&self) -> String {
        "2026-01-01T00:00:00Z".to_string()
    }
}

pub struct FixedVersion;

impl VersionSource for FixedVersion {
    fn app_version(&self) -> String {
        "test-version".to_string()
    }
}

/// The launch of the goldens: the Python entry script of a sample project.
pub fn sample_launch() -> Launch {
    Launch::Launched {
        program: vec![
            "python3".to_string(),
            "-I".to_string(),
            "/sample/manage.py".to_string(),
        ],
        root: PathBuf::from("/sample"),
    }
}

/// The JSON of a golden file.
pub fn golden(name: &str) -> Value {
    let path = Path::new(GOLDEN_DIR).join(name);
    let text = std::fs::read_to_string(&path).unwrap_or_else(|error| panic!("{path:?}: {error}"));
    serde_json::from_str(&text).unwrap_or_else(|error| panic!("{path:?}: {error}"))
}

fn sha256_hex(text: &str) -> String {
    format!("{:x}", Sha256::digest(text.as_bytes()))
}

/// What is pinned of a long text: its size, its first lines and a hash of all
/// of it. The same as the Python golden test's `describe`.
pub fn describe(content: &str) -> Value {
    let lines: Vec<&str> = content.split('\n').collect();
    json!({
        "head": &lines[..lines.len().min(6)],
        "length": content.chars().count(),
        "lines": lines.len(),
        "sha256": sha256_hex(content),
    })
}

/// The hook script: its header and its RULES line in full, the shared script
/// by hash. The same as the Python golden test's `describe_hook`.
pub fn describe_hook(content: &str) -> Value {
    let lines: Vec<&str> = content.split('\n').collect();
    let at = lines
        .iter()
        .position(|line| line.starts_with("RULES = "))
        .expect("a hook script has a RULES line");
    let rest = lines[at + 1..].join("\n");
    json!({
        "length": content.chars().count(),
        "prefix": &lines[..=at],
        "rest_lines": lines.len() - at - 1,
        "rest_sha256": sha256_hex(&rest),
    })
}

/// The envelope of an `emit` run with its `content` text described, not repeated.
pub fn digested(envelope: &Value) -> Value {
    let data = &envelope["data"];
    let Some(content) = data["content"].as_str() else {
        return envelope.clone();
    };
    let shown = if data["target"] == "hook" {
        describe_hook(content)
    } else {
        describe(content)
    };
    let mut digested = envelope.clone();
    digested["data"]["content"] = shown;
    digested
}

/// A series of runs of one app against one ledger file, in a directory of its own.
pub struct Session {
    app: AppSpec,
    ledger: FileLedger,
}

impl Session {
    /// A session in the empty directory `name` of the tests' scratch space. The
    /// ledger does not exist yet: the first run is `init`, or `start_empty`.
    pub fn new(app: AppSpec, name: &str) -> Session {
        let root = Path::new(SESSIONS).join(name);
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        let ledger = FileLedger::under(&root, app.package());
        Session { app, ledger }
    }

    /// Make the empty ledger, as the goldens that start without `init` have it.
    pub fn start_empty(&self) {
        self.ledger.create().unwrap();
    }

    pub fn ledger_path(&self) -> &Path {
        self.ledger.path()
    }

    /// One command line, as the program would run it with no launch, by `actor`:
    /// what it printed (one line of JSON) and its exit code.
    pub fn run(&self, actor: &str, argv: &[String]) -> (Value, i32) {
        let actors = SettingActor::new(Some(actor.to_string()));
        let ports = Ports {
            ledger: &self.ledger,
            clock: &FixedClock,
            version: &FixedVersion,
            actors: &actors,
            codec: &Sha256Codec,
        };
        let got = execute(&self.app, &ports, &Launch::NoLaunch, argv);
        assert!(
            !got.stdout.contains('\n'),
            "{argv:?}: the envelope is one line"
        );
        (serde_json::from_str(&got.stdout).unwrap(), got.code)
    }

    /// Run a golden step and check that the envelope and the exit code are the golden's.
    pub fn replay(&self, number: usize, step: &Value) {
        let argv: Vec<String> = step["argv"]
            .as_array()
            .unwrap()
            .iter()
            .map(|word| word.as_str().unwrap().to_string())
            .collect();
        let actor = step["actor"].as_str().unwrap();
        let (envelope, code) = self.run(actor, &argv);
        assert_eq!(envelope, step["envelope"], "step {number}: {argv:?}");
        assert_eq!(
            i64::from(code),
            step["exit_code"].as_i64().unwrap(),
            "step {number}: {argv:?}"
        );
    }

    /// Run a golden step of `emit`, whose golden holds the content described
    /// (`digested`), and check that the envelope described the same way and the
    /// exit code are the golden's.
    pub fn replay_digested(&self, number: usize, step: &Value) {
        let argv: Vec<String> = step["argv"]
            .as_array()
            .unwrap()
            .iter()
            .map(|word| word.as_str().unwrap().to_string())
            .collect();
        let (envelope, code) = self.run(step["actor"].as_str().unwrap(), &argv);
        assert_eq!(
            digested(&envelope),
            step["envelope"],
            "step {number}: {argv:?}"
        );
        assert_eq!(
            i64::from(code),
            step["exit_code"].as_i64().unwrap(),
            "step {number}: {argv:?}"
        );
    }

    /// Run every step of a golden session in order.
    pub fn replay_all(&self, steps: &[Value]) {
        for (index, step) in steps.iter().enumerate() {
            self.replay(index + 1, step);
        }
    }

    /// The ledger's records: the number of them, and whether their chain holds.
    pub fn records(&self) -> (usize, Verification) {
        let text = std::fs::read_to_string(self.ledger.path()).unwrap();
        let records: Vec<_> = text.lines().map(|line| from_line(line).unwrap()).collect();
        (records.len(), chain::verify(&records, &Sha256Codec))
    }
}
