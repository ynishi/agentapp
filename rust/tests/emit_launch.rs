//! What the renderers write when the app was started from a known entry script,
//! and when it was not. Where the app was started is a value the test gives:
//! the launch of the Python goldens, so a hand-off line and the entry in the
//! hook's rules are the same text. The long texts are described as the Python
//! golden test describes them (`describe`, `describe_hook`).

mod common;

use agentapp::adapter::builtin::builtin_specs;
use agentapp::adapter::cli::AppSpec;
use agentapp::adapter::contract::{AppContract, Launch, app_contract};
use agentapp::adapter::emit::{
    HookTarget, Rendered, Settings, render_agents, render_hook, render_skill,
};
use agentapp::apps::{plan, viewpoint};
use common::{describe, describe_hook, golden, sample_launch};
use serde_json::{Value, json};

fn contract_of(app: &AppSpec, launch: &Launch) -> AppContract {
    app_contract(
        app.package(),
        app.summary(),
        app.machine(),
        &app.specs(),
        &builtin_specs(),
        launch,
    )
}

/// What a fragment is when it is written as a plain object: a thing that is
/// not a hook has an empty one.
fn settings_plain(settings: &Settings) -> Value {
    match settings {
        Settings::NoSettings => json!({}),
        Settings::Fragment(fragment) => json!({
            "command": fragment.command,
            "event": fragment.event,
            "matcher": fragment.matcher,
            "timeout": fragment.timeout,
        }),
    }
}

fn shown(rendered: &Rendered, how: fn(&str) -> Value) -> Value {
    json!({
        "filename": rendered.filename,
        "notes": rendered.notes,
        "settings": settings_plain(&rendered.settings),
        "content": how(&rendered.content),
    })
}

#[test]
fn what_emit_writes_with_a_launch_matches_the_golden() {
    let (plan, viewpoint) = (plan::app().unwrap(), viewpoint::app().unwrap());
    let plan_contract = contract_of(&plan, &sample_launch());
    let viewpoint_contract = contract_of(&viewpoint, &sample_launch());
    let no_launch = contract_of(&plan, &Launch::NoLaunch);
    let skill = render_skill(&plan_contract);
    let got = json!({
        "plan_skill": {
            "filename": skill.filename,
            "notes": skill.notes,
            "content": skill.content.split('\n').collect::<Vec<_>>(),
        },
        "plan_agents": shown(&render_agents(&plan_contract), describe),
        "plan_hook": shown(&render_hook(&plan_contract, &HookTarget::Guard), describe_hook),
        "plan_hook_without_launch": shown(&render_hook(&no_launch, &HookTarget::Guard), describe_hook),
        "viewpoint_skill": shown(&render_skill(&viewpoint_contract), describe),
        "viewpoint_hook": shown(
            &render_hook(&viewpoint_contract, &HookTarget::Guard),
            describe_hook,
        ),
    });
    assert_eq!(got, golden("emit_launch.json"));
}
