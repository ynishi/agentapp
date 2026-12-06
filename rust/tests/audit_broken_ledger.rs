//! A ledger whose chain does not hold: `audit verify` names the record that
//! breaks, fails and appends nothing, and every other command stops as
//! unusable. The golden's ledger is two runs of which the second is rewritten
//! to say it failed, with the hash it had.

mod common;

use agentapp::apps::plan;
use common::{Session, golden};
use serde_json::Value;

#[test]
fn verify_names_the_broken_record_and_every_other_command_stops() {
    let steps = golden("audit_broken_ledger.json");
    let steps = steps.as_array().unwrap();
    assert_eq!(steps.len(), 4);
    let session = Session::new(plan::app().unwrap(), "audit_broken_ledger");
    session.start_empty();
    session.replay(1, &steps[0]);
    session.replay(2, &steps[1]);

    // Not what its hash says: the applied call made to look failed.
    let path = session.ledger_path();
    let text = std::fs::read_to_string(path).unwrap();
    let mut lines: Vec<String> = text.lines().map(str::to_string).collect();
    assert_eq!(lines.len(), 2);
    let mut second: Value = serde_json::from_str(&lines[1]).unwrap();
    second["status"] = Value::from("failed");
    second["transition"] = Value::Null;
    lines[1] = second.to_string();
    std::fs::write(path, format!("{}\n", lines.join("\n"))).unwrap();

    session.replay(3, &steps[2]);
    session.replay(4, &steps[3]);
    // Neither run appended to the broken ledger.
    let after = std::fs::read_to_string(path).unwrap();
    assert_eq!(after.lines().count(), 2);
}
