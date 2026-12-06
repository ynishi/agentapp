//! What the guide prints of the contract, with and without a launch. Where the
//! app was started is a value the test gives: the launch of the Python goldens,
//! so a hand-off line is the same text.

mod common;

use agentapp::adapter::builtin::builtin_specs;
use agentapp::adapter::cli::AppSpec;
use agentapp::adapter::contract::{Launch, app_contract};
use agentapp::adapter::envelope::{contract_data, data_json};
use agentapp::apps::{plan, viewpoint};
use common::{golden, sample_launch};
use serde_json::{Value, json};

fn guide_data(app: &AppSpec, launch: &Launch) -> Value {
    let contract = app_contract(
        app.package(),
        app.summary(),
        app.machine(),
        &app.specs(),
        &builtin_specs(),
        launch,
    );
    data_json(&contract_data(&contract))
}

#[test]
fn the_contract_with_and_without_a_launch_matches_the_golden() {
    let (plan, viewpoint) = (plan::app().unwrap(), viewpoint::app().unwrap());
    let got = json!({
        "plan": guide_data(&plan, &sample_launch()),
        "plan_without_launch": guide_data(&plan, &Launch::NoLaunch),
        "viewpoint": guide_data(&viewpoint, &sample_launch()),
    });
    assert_eq!(got, golden("guide_launch.json"));
}
