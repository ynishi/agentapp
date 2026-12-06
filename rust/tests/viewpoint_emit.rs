//! What `emit` writes for the viewpoint app, run through the program with no
//! launch: the hook, then the skill. The golden holds each content described,
//! as the Python golden test describes it.

mod common;

use agentapp::app::chain::Verification;
use agentapp::apps::viewpoint;
use common::{Session, golden};

#[test]
fn the_hook_and_the_skill_without_a_launch_match_the_golden() {
    let steps = golden("viewpoint_emit.json");
    let steps = steps.as_array().unwrap();
    assert_eq!(steps.len(), 2);
    let session = Session::new(viewpoint::app().unwrap(), "viewpoint_emit");
    session.start_empty();
    for (index, step) in steps.iter().enumerate() {
        session.replay_digested(index + 1, step);
    }
    assert_eq!(session.records(), (steps.len(), Verification::Sound));
}
