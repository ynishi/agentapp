//! The viewpoint session: the 17 steps of the golden session, run through the
//! Rust viewpoint app in the same order by the same actors. Each step's
//! envelope and exit code must be what the Python implementation wrote, and the
//! ledger the steps left must hold.

mod common;

use agentapp::app::chain::Verification;
use agentapp::apps::viewpoint;
use common::{Session, golden};

#[test]
fn the_session_matches_the_golden_and_leaves_a_sound_ledger() {
    let steps = golden("viewpoint_session.json");
    let steps = steps.as_array().unwrap();
    assert_eq!(steps.len(), 17);
    let session = Session::new(viewpoint::app().unwrap(), "viewpoint_session");
    // The golden session starts without `init`: its first record is the first proposal.
    session.start_empty();
    session.replay_all(steps);
    assert_eq!(session.records(), (steps.len(), Verification::Sound));
}
