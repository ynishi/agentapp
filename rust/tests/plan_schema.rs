//! The schema of the envelope and of every command of the plan app: the one
//! `schema` run of the golden, which is made the same by both implementations.

mod common;

use agentapp::apps::plan;
use common::{Session, golden};

#[test]
fn the_schema_run_matches_the_golden() {
    let step = golden("plan_schema.json");
    let session = Session::new(plan::app().unwrap(), "plan_schema");
    // The golden's ledger is empty and exists: the run is its first record.
    session.start_empty();
    session.replay(1, &step);
}
