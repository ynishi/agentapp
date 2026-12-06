//! The plan session: the 19 steps of the golden session (`init` to `audit
//! verify`), run through the Rust plan app. Each step's envelope and exit code
//! must be what the Python implementation wrote, and the ledger the steps left
//! must hold.

mod common;

use agentapp::app::chain::Verification;
use agentapp::apps::plan;
use common::{Session, golden};

#[test]
fn the_session_matches_the_golden_and_leaves_a_sound_ledger() {
    let steps = golden("plan_session.json");
    let steps = steps.as_array().unwrap();
    assert_eq!(steps.len(), 19);
    let session = Session::new(plan::app().unwrap(), "plan_session");
    session.replay_all(steps);
    // Every run is recorded, whatever its outcome: one record per step.
    assert_eq!(session.records(), (steps.len(), Verification::Sound));
}
