//! What `emit` writes for the plan app, run through the program with no launch:
//! the skill, the AGENTS.md section and the hook. The golden holds each
//! content described (its size, its first lines and a hash), as the Python
//! golden test describes it, so the Rust text is the Python text.

mod common;

use agentapp::app::chain::Verification;
use agentapp::apps::plan;
use common::{Session, golden};

#[test]
fn each_target_without_a_launch_matches_the_golden() {
    let steps = golden("plan_emit.json");
    let steps = steps.as_array().unwrap();
    assert_eq!(steps.len(), 3);
    let session = Session::new(plan::app().unwrap(), "plan_emit");
    // The golden's ledger is empty and exists: the first run is its first record.
    session.start_empty();
    for (index, step) in steps.iter().enumerate() {
        session.replay_digested(index + 1, step);
    }
    assert_eq!(session.records(), (steps.len(), Verification::Sound));
}
