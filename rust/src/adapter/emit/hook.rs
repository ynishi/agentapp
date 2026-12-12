//! The hook: its rules, and the script that applies them.
//!
//! The two scripts are the files `hook_guard.py` and `hook_context.py`. They
//! are written out as they are, with the JSON of the rules put in the place
//! marked `@@RULES@@` (and, for the guard, the event and the tool in the places
//! marked `@@EVENT@@` and `@@TOOL@@`); nothing of a script is built here.

use std::path::Path;

use serde::Serialize;
use serde_json::Value;

use crate::adapter::contract::{AppContract, HandOff, Launch, Who};
use crate::domain::actor::ActorKind;

use super::python::{json_dumps, repr};
use super::request::{Context, HookTarget};
use super::{
    GUARD_MATCHER, HOOK_ACTOR_NAME, HOOK_FILENAME, HOOK_TIMEOUT, HookEventName, Rendered,
    SAME_NAME, SETTINGS_TIMEOUT, Settings, SettingsFragment, TAKE_CONTENT, TRUNCATED,
    settings_command,
};

const GUARD_BODY: &str = include_str!("hook_guard.py");
const CONTEXT_BODY: &str = include_str!("hook_context.py");

/// A command only a person may run, and what to tell the caller instead.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HookCommand {
    pub command: String,
    pub hand_off: HandOff,
}

/// The rules of the guard. `entry` is where the app was started: the hook
/// looks for the entry script's file name in a command, and has none to look
/// for with `NoLaunch`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HookRules {
    pub env_var: &'static str,
    pub entry: Launch,
    pub commands: Vec<HookCommand>,
}

/// The rules of the hook: every command of every human-only transition, all
/// sharing that transition's hand-off, and where the app was started.
///
/// This is the one place that decides which commands the hook stops.
pub fn hook_rules(contract: &AppContract) -> HookRules {
    let commands = contract
        .transitions
        .iter()
        .filter_map(|transition| match &transition.who {
            Who::HumanOnly { hand_off } => Some((transition, hand_off)),
            Who::Open { .. } => None,
        })
        .flat_map(|(transition, hand_off)| {
            transition.taken_by.iter().map(move |name| HookCommand {
                command: name.clone(),
                hand_off: hand_off.clone(),
            })
        })
        .collect();
    HookRules {
        env_var: contract.actor.env_var,
        entry: contract.launch.clone(),
        commands,
    }
}

/// The sentence the hook prints when a human-only command is run: what to do instead.
pub fn hand_off_reason(handed: &HandOff) -> String {
    let what = match handed {
        HandOff::PersonLine(text) => format!("hand the person this line as it is: {text}"),
        HandOff::NoLaunch => {
            "no line is available: the app was not started from its entry script".to_string()
        }
        HandOff::NoCommand => "no line is available: no command takes the transition".to_string(),
    };
    format!("this command needs a person: {what}")
}

// The rules as the guard script reads them (`RULES`): a wire DTO each.

#[derive(Serialize)]
struct HookCommandWire {
    command: String,
    reason: String,
}

#[derive(Serialize)]
struct HookRulesWire {
    env_var: String,
    /// The entry script's file name, null when it is not known.
    entry: Option<String>,
    human_prefix: String,
    claiming: String,
    commands: Vec<HookCommandWire>,
}

/// The file name of what was started: the last word of the program.
fn entry_name(launch: &Launch) -> Option<String> {
    let entry = launch.entry()?;
    let name = Path::new(entry).file_name();
    Some(name.map_or_else(
        || entry.to_string(),
        |name| name.to_string_lossy().into_owned(),
    ))
}

/// The rules of the hook in the form the script reads them.
///
/// `human_prefix` is how a person's actor value starts and `claiming` the
/// reason to print when a caller claims to be one. Each command carries the
/// reason to print for it (`hand_off_reason`).
fn hook_rules_wire(rules: &HookRules, human_prefix: &str, claiming: String) -> HookRulesWire {
    HookRulesWire {
        env_var: rules.env_var.to_string(),
        entry: entry_name(&rules.entry),
        human_prefix: human_prefix.to_string(),
        claiming,
        commands: rules
            .commands
            .iter()
            .map(|command| HookCommandWire {
                command: command.command.clone(),
                reason: hand_off_reason(&command.hand_off),
            })
            .collect(),
    }
}

/// How a person's actor value starts: `human:`.
fn human_prefix() -> String {
    format!("{}:", ActorKind::Human.as_str())
}

/// The `RULES = ...` line of a script: the rules as a JSON text that the
/// script reads with `json.loads`, written as a Python string.
fn rules_line(wire: &impl Serialize) -> String {
    let value: Value = serde_json::to_value(wire).expect("the rules of a hook are always JSON");
    format!("RULES = json.loads({})", repr(&json_dumps(&value)))
}

/// The sentence the hook prints when a caller claims to be a person.
fn claiming_text(contract: &AppContract) -> String {
    let actor = &contract.actor;
    format!(
        "do not claim to be a person: write {}={} literally \
         (a value with $ or a backtick cannot be checked); hand a step that needs a person to them.",
        actor.env_var, actor.ai_form
    )
}

fn guard_header(contract: &AppContract, rules: &HookRules) -> String {
    let pre_tool_use = HookEventName::PreToolUse.as_str();
    let mut lines = vec![
        "#!/usr/bin/env python3".to_string(),
        format!(
            "# {HOOK_FILENAME}: a Claude Code {pre_tool_use} hook for the {} app.",
            contract.package
        ),
        "# Generated by the emit command of agentapp; emit it again instead of editing this."
            .to_string(),
        "#".to_string(),
        format!("# It denies a {GUARD_MATCHER} command that:"),
        format!(
            "#   1. claims to be a person: sets {} to a value starting with {}",
            rules.env_var,
            human_prefix()
        ),
        "#      (or to a value with $ or a backtick, which cannot be checked here);".to_string(),
        "#   2. runs a command only a person may run, through the app's entry script.".to_string(),
        "#".to_string(),
        "# It is not a trust boundary. It reads the command text, so a caller that means to get"
            .to_string(),
        "# around it can; it stops the plain mistakes of an agent that has not been told."
            .to_string(),
        "# It works only inside Claude Code.".to_string(),
    ];
    if matches!(rules.entry, Launch::NoLaunch) {
        lines.extend(
            [
                "#",
                "# The app was not started from its entry script when this was emitted, so the",
                "# entry script is not known: only check 1 is active, and check 2 is off.",
            ]
            .map(str::to_string),
        );
    }
    lines.extend([
        "#".to_string(),
        format!("# Install: in settings.json, under hooks.{pre_tool_use}, add an entry with the matcher"),
        format!("# \"{GUARD_MATCHER}\" and a hook of type \"command\" whose command runs this script, for example"),
        format!("# python3 /path/to/{HOOK_FILENAME}"),
    ]);
    lines.join("\n") + "\n"
}

fn render_guard(contract: &AppContract) -> Rendered {
    let pre_tool_use = HookEventName::PreToolUse.as_str();
    let rules = hook_rules(contract);
    let wire = hook_rules_wire(&rules, &human_prefix(), claiming_text(contract));
    let body = GUARD_BODY
        .replace("@@RULES@@", &rules_line(&wire))
        .replace("@@EVENT@@", pre_tool_use)
        .replace("@@TOOL@@", GUARD_MATCHER);
    let content = format!("{}\n{body}", guard_header(contract, &rules));
    let steps = format!(
        "Save this as {HOOK_FILENAME} (for example in .claude/hooks/), then merge `settings` \
         of this envelope's data into the hooks of settings.json: it is the entry that runs \
         this script under hooks.{pre_tool_use}, for the tool {GUARD_MATCHER}. emit does not write \
         settings.json. {SAME_NAME}"
    );
    let mut scope =
        "The hook works only inside Claude Code and is not a trust boundary. ".to_string();
    if matches!(rules.entry, Launch::NoLaunch) {
        scope.push_str(
            "The app was not started from its entry script, so only the check that stops a \
             caller from claiming to be a person is active; run emit through the entry \
             script to turn on the check for commands only a person may run. ",
        );
    }
    let settings = SettingsFragment {
        event: pre_tool_use.to_string(),
        matcher: Some(GUARD_MATCHER.to_string()),
        command: settings_command(HOOK_FILENAME),
        timeout: SETTINGS_TIMEOUT,
    };
    Rendered {
        filename: HOOK_FILENAME.to_string(),
        content,
        notes: format!("{steps}{scope}{TAKE_CONTENT}"),
        settings: Settings::Fragment(settings),
    }
}

// The context hook: a script that runs a read command and adds its text to the context.

/// The context hook's rules as its script reads them (`RULES`).
///
/// `argv` is the whole command to run (the program that starts the app, then
/// the read command), so the script knows no form of its own. `actor_env` and
/// `actor` are the variable and the value that name the hook as the caller.
#[derive(Serialize)]
struct ContextRulesWire {
    event: String,
    argv: Vec<String>,
    root: String,
    max_chars: i64,
    timeout: u32,
    passes_source: bool,
    truncated: String,
    actor_env: String,
    actor: String,
}

fn context_rules_wire(contract: &AppContract, context: &Context) -> ContextRulesWire {
    let mut argv = context.program().to_vec();
    argv.push(context.read().name().to_string());
    ContextRulesWire {
        event: context.on().name().to_string(),
        argv,
        root: context.root().display().to_string(),
        max_chars: context.max_chars(),
        timeout: HOOK_TIMEOUT,
        passes_source: context.on().passes_source(),
        truncated: TRUNCATED.to_string(),
        actor_env: contract.actor.env_var.to_string(),
        actor: hook_actor(),
    }
}

/// How the hook names itself when it runs the read command: `ai:hook`.
fn hook_actor() -> String {
    format!("{}:{HOOK_ACTOR_NAME}", ActorKind::Ai.as_str())
}

fn context_filename(context: &Context) -> String {
    format!("agentapp_{}_hook.py", context.on().name().to_lowercase())
}

fn context_header(contract: &AppContract, context: &Context, filename: &str) -> String {
    let mut lines = vec![
        "#!/usr/bin/env python3".to_string(),
        format!(
            "# {filename}: a Claude Code {} hook for the {} app.",
            context.on().name(),
            contract.package
        ),
        "# Generated by the emit command of agentapp; emit it again instead of editing this."
            .to_string(),
        "# The limit on the text it adds is changed with --max-chars, not here.".to_string(),
        "#".to_string(),
        format!(
            "# When Claude Code runs it, it runs the read command `{}` of the app",
            context.read().name()
        ),
        format!(
            "# as {} and adds the command's text to the context. If anything goes",
            hook_actor()
        ),
        "# wrong it adds nothing, writes one line to stderr (agentapp hook: <kind>) and exits 0,"
            .to_string(),
        "# so the session goes on.".to_string(),
        "#".to_string(),
        "# The command gets the event, the session id and the working directory in".to_string(),
        "# AGENTAPP_HOOK_EVENT, AGENTAPP_HOOK_SESSION_ID and AGENTAPP_HOOK_CWD".to_string(),
    ];
    lines.push(if context.on().passes_source() {
        "# and the source of the session in AGENTAPP_HOOK_SOURCE.".to_string()
    } else {
        "# (never the prompt).".to_string()
    });
    lines.extend(
        [
            "# Like any run of a command, each run adds one line to the app's ledger, under its lock.",
            "#",
            "# Install: merge the `settings` that emit printed into the hooks of settings.json.",
        ]
        .map(str::to_string),
    );
    lines.join("\n") + "\n"
}

fn render_context_hook(contract: &AppContract, context: &Context) -> Rendered {
    let filename = context_filename(context);
    let wire = context_rules_wire(contract, context);
    let body = CONTEXT_BODY.replace("@@RULES@@", &rules_line(&wire));
    let content = format!("{}\n{body}", context_header(contract, context, &filename));
    let event = context.on().name();
    let matcher = context.on().matcher();
    let when = match &matcher {
        None => event.to_string(),
        Some(matcher) => format!("{event} (matcher {matcher})"),
    };
    let notes = format!(
        "Save this as {filename} (for example in .claude/hooks/), then merge `settings` of \
         this envelope's data into the hooks of settings.json: it is the entry that runs this \
         script on {when}. emit does not write settings.json. {SAME_NAME}\
         Two {event} hooks of one app (another --run or --matcher) also share the file name \
         {filename}: save the second under another name in the same way. \
         When it runs, the script runs `{read}` from {root} as \
         {actor} and adds its text to the context, cut to \
         {max_chars} characters; if anything goes wrong it adds nothing and says why on \
         stderr. Each run is recorded in the app's ledger like any other run and takes its \
         lock, so a {prompt_submit} hook adds a line for every prompt. \
         The project root and the entry script are written into the script as absolute paths \
         of this machine: emit it again on each checkout instead of sharing it. \
         {TAKE_CONTENT}",
        read = context.read().name(),
        root = context.root().display(),
        actor = hook_actor(),
        max_chars = context.max_chars(),
        prompt_submit = HookEventName::UserPromptSubmit.as_str(),
    );
    let settings = SettingsFragment {
        event: event.to_string(),
        matcher,
        command: settings_command(&filename),
        timeout: SETTINGS_TIMEOUT,
    };
    Rendered {
        filename,
        content,
        notes,
        settings: Settings::Fragment(settings),
    }
}

/// The guard (`PreToolUse`) or a context hook (`SessionStart`, `UserPromptSubmit`).
pub fn render_hook(contract: &AppContract, target: &HookTarget) -> Rendered {
    match target {
        HookTarget::Guard => render_guard(contract),
        HookTarget::Context(context) => render_context_hook(contract, context),
    }
}

#[cfg(test)]
mod tests {
    use std::path::PathBuf;

    use super::*;
    use crate::adapter::builtin::builtin_specs;
    use crate::adapter::contract::app_contract;
    use crate::adapter::emit::{
        ContextEvent, EmitRequest, SessionSource, SessionSources, emit_request,
    };
    use crate::apps::{plan, viewpoint};

    fn launch() -> Launch {
        Launch::Launched {
            program: vec![
                "python3".to_string(),
                "-I".to_string(),
                "/sample/manage.py".to_string(),
            ],
            root: PathBuf::from("/sample"),
        }
    }

    fn contract_of(app: &crate::adapter::cli::AppSpec, launch: &Launch) -> AppContract {
        app_contract(
            app.package(),
            app.summary(),
            app.machine(),
            &app.specs(),
            &builtin_specs(),
            launch,
        )
    }

    fn commands(rules: &HookRules) -> Vec<&str> {
        rules.commands.iter().map(|c| c.command.as_str()).collect()
    }

    #[test]
    fn the_rules_pick_up_every_command_of_every_human_only_transition() {
        let plan = plan::app().unwrap();
        let rules = hook_rules(&contract_of(&plan, &launch()));
        // The open transitions (new, propose, start, done) add nothing.
        assert_eq!(commands(&rules), ["approve", "reject"]);
        assert_eq!(rules.env_var, "AGENTAPP_ACTOR");
        assert_eq!(rules.entry, launch());

        let viewpoint = viewpoint::app().unwrap();
        let rules = hook_rules(&contract_of(&viewpoint, &launch()));
        assert_eq!(commands(&rules), ["adopt", "reject", "retire", "decline"]);

        // A contract may tie several commands to one transition: each is picked
        // up, all with the transition's hand-off. A human-only transition no
        // command takes adds none.
        let mut contract = contract_of(&plan, &launch());
        for transition in &mut contract.transitions {
            match transition.name.as_str() {
                "approve" => transition.taken_by.push("approve-all".to_string()),
                "reject" => transition.taken_by.clear(),
                _ => {}
            }
        }
        let rules = hook_rules(&contract);
        assert_eq!(commands(&rules), ["approve", "approve-all"]);
        let approve = contract
            .transitions
            .iter()
            .find(|t| t.name == "approve")
            .unwrap();
        let Who::HumanOnly { hand_off } = &approve.who else {
            panic!("approve is human only");
        };
        assert!(rules.commands.iter().all(|c| &c.hand_off == hand_off));
    }

    #[test]
    fn the_rules_name_no_entry_when_the_app_was_not_started_from_one() {
        let plan = plan::app().unwrap();
        let rules = hook_rules(&contract_of(&plan, &Launch::NoLaunch));
        assert_eq!(rules.entry, Launch::NoLaunch);
        assert!(
            rules
                .commands
                .iter()
                .all(|c| c.hand_off == HandOff::NoLaunch)
        );
        assert_eq!(entry_name(&launch()), Some("manage.py".to_string()));
        assert_eq!(entry_name(&Launch::NoLaunch), None);
    }

    #[test]
    fn a_context_hook_runs_the_read_command_through_the_program() {
        let plan = plan::app().unwrap();
        let contract = contract_of(&plan, &launch());
        let request = emit_request(
            &contract,
            "hook",
            Some("SessionStart"),
            Some("status"),
            Some("resume|startup"),
            None,
        )
        .unwrap();
        let EmitRequest::Hook(target) = &request else {
            panic!("expected a hook, got {request:?}");
        };
        let HookTarget::Context(context) = target else {
            panic!("expected a context hook, got {target:?}");
        };
        assert_eq!(
            *context.on(),
            ContextEvent::SessionStart(SessionSources::Only(
                [SessionSource::Resume, SessionSource::Startup]
                    .into_iter()
                    .collect()
            ))
        );
        let rendered = render_hook(&contract, target);
        assert_eq!(rendered.filename, "agentapp_sessionstart_hook.py");
        assert_eq!(
            rendered.settings,
            Settings::Fragment(SettingsFragment {
                event: "SessionStart".to_string(),
                matcher: Some("resume|startup".to_string()),
                command:
                    "python3 \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/agentapp_sessionstart_hook.py"
                        .to_string(),
                timeout: 10,
            })
        );
        assert!(
            rendered
                .content
                .contains("\"argv\": [\"python3\", \"-I\", \"/sample/manage.py\", \"status\"]")
        );
        assert!(rendered.content.contains("\"max_chars\": 10000"));
        assert!(rendered.content.contains("\"passes_source\": true"));
        assert!(!rendered.content.contains("@@"));
    }
}
