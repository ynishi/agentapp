//! The next steps of a run, written with a hand-off line, none because the
//! launch is not known, none because no command takes the step, and for a step
//! another kind of actor takes. The steps are made by the domain's `next_steps`
//! and the adapter's `step_view`, with the launch of the Python goldens.

mod common;

use agentapp::adapter::contract::{CommandSpec, Launch};
use agentapp::adapter::envelope::{step_json, step_view};
use agentapp::apps::{plan, viewpoint};
use agentapp::domain::actor::{Actor, ActorKind};
use agentapp::domain::machine::{Ids, Machine, Rule, next_steps};
use common::{golden, sample_launch};
use serde_json::{Value, json};

fn steps_of(
    machine: &Machine,
    specs: &[CommandSpec],
    launch: &Launch,
    state: Option<&str>,
    actor: &str,
    subject: Option<&str>,
) -> Value {
    let actor = Actor::parse(actor).unwrap();
    let steps: Vec<Value> = next_steps(machine, state, &actor, subject, &[])
        .iter()
        .map(|step| step_json(&step_view(step, specs, launch)))
        .collect();
    Value::Array(steps)
}

#[test]
fn the_steps_are_written_as_the_golden_writes_them() {
    const STATES: &[&str] = &["a", "b"];
    const RULES: &[Rule] = &[
        Rule::new("auto", &["a"], "b", &[ActorKind::Ai], &[]),
        Rule::new("both", &["a"], "b", &[ActorKind::Ai, ActorKind::Human], &[]),
    ];
    let ai_only = Machine::new(STATES, RULES, Ids::GivenIds).unwrap();
    let plan_app = plan::app().unwrap();
    let plan_specs = plan_app.specs();
    let without_commands: Vec<CommandSpec> = plan_specs
        .iter()
        .filter(|spec| spec.name != "approve" && spec.name != "reject")
        .cloned()
        .collect();
    let viewpoint_specs = viewpoint::app().unwrap().specs();
    let (plan_machine, viewpoint_machine) =
        (plan::machine::machine(), viewpoint::machine::machine());
    let launch = sample_launch();
    let cases = [
        (
            "a human step, handed over as a line",
            steps_of(
                plan_machine,
                &plan_specs,
                &launch,
                Some("proposed"),
                "ai:bot",
                Some("P-1"),
            ),
        ),
        (
            "a human step, no launch",
            steps_of(
                plan_machine,
                &plan_specs,
                &Launch::NoLaunch,
                Some("proposed"),
                "ai:bot",
                Some("P-1"),
            ),
        ),
        (
            "a human step, no command takes it",
            steps_of(
                plan_machine,
                &without_commands,
                &launch,
                Some("proposed"),
                "ai:bot",
                Some("P-1"),
            ),
        ),
        (
            "a step the actor may take",
            steps_of(
                plan_machine,
                &plan_specs,
                &launch,
                Some("draft"),
                "human:alice",
                Some("P-2"),
            ),
        ),
        (
            "a step that creates a subject",
            steps_of(plan_machine, &plan_specs, &launch, None, "ai:bot", None),
        ),
        (
            "human steps of the viewpoint machine",
            steps_of(
                viewpoint_machine,
                &viewpoint_specs,
                &launch,
                Some("revising"),
                "ai:bot",
                Some("V-1"),
            ),
        ),
        (
            "a step for another kind of actor",
            steps_of(
                &ai_only,
                &plan_specs,
                &launch,
                Some("a"),
                "human:alice",
                Some("S-1"),
            ),
        ),
    ];
    let got: Vec<Value> = cases
        .into_iter()
        .map(|(case, steps)| json!({"case": case, "steps": steps}))
        .collect();
    assert_eq!(Value::Array(got), golden("next_steps_hand_off.json"));
}
