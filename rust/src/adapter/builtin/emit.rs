//! emit: the app's contract written for an agent: a skill, an AGENTS.md section
//! or a hook.
//!
//! It writes no file. The rendered text and the name to save it under are in the
//! envelope's `data` (`target`, `filename`, `content`, `notes`), and the `text`
//! says where to put it. For a hook, `settings` is the entry of `settings.json`
//! that runs it (`null` for the skill and the section).
//!
//! `--event`, `--run`, `--matcher` and `--max-chars` choose a hook: with no
//! `--event` it is the `PreToolUse` guard; with `SessionStart` or
//! `UserPromptSubmit` it runs the read command named by `--run` and adds its
//! text to the context. Which options may go together is decided by
//! `emit_request`, not here; what is written is `adapter::emit`'s.

use std::collections::BTreeMap;

use clap::builder::PossibleValuesParser;
use clap::{Arg, ArgMatches, Command as ClapCommand, value_parser};
use serde::Serialize;

use crate::adapter::builtin::{Builtin, BuiltinContext, Plan};
use crate::adapter::emit::{
    EVENTS, EmitRequest, Rendered, Settings, SettingsFragment, TARGETS, emit_request, problem_info,
    render_agents, render_hook, render_skill,
};
use crate::adapter::envelope::data_of;
use crate::app::run::{Exec, executor};
use crate::domain::outcome::{Data, Done, ErrorInfo, FailedRun};

pub struct Emit;

// The wire of `settings`: the shape of the `hooks` entry of `settings.json`.
// An entry with no matcher has no `matcher` key, so it is a form of its own.

#[derive(Serialize)]
struct CommandHookWire {
    command: String,
    timeout: u32,
    #[serde(rename = "type")]
    kind: &'static str,
}

#[derive(Serialize)]
#[serde(untagged)]
enum GroupWire {
    Matched {
        hooks: Vec<CommandHookWire>,
        matcher: String,
    },
    Unmatched {
        hooks: Vec<CommandHookWire>,
    },
}

#[derive(Serialize)]
struct SettingsWire {
    hooks: BTreeMap<String, Vec<GroupWire>>,
}

/// The one place a settings fragment becomes its wire; no fragment is null.
fn settings_wire(settings: &Settings) -> Option<SettingsWire> {
    let Settings::Fragment(SettingsFragment {
        event,
        matcher,
        command,
        timeout,
    }) = settings
    else {
        return None;
    };
    let hooks = vec![CommandHookWire {
        command: command.clone(),
        timeout: *timeout,
        kind: "command",
    }];
    let group = match matcher {
        None => GroupWire::Unmatched { hooks },
        Some(matcher) => GroupWire::Matched {
            hooks,
            matcher: matcher.clone(),
        },
    };
    Some(SettingsWire {
        hooks: BTreeMap::from([(event.clone(), vec![group])]),
    })
}

/// What the envelope's `data` holds: the target, and what was rendered for it.
#[derive(Serialize)]
struct EmittedWire<'a> {
    target: &'a str,
    filename: &'a str,
    content: &'a str,
    notes: &'a str,
    settings: Option<SettingsWire>,
}

fn emitted_data(target: &str, rendered: &Rendered) -> Data {
    let wire = EmittedWire {
        target,
        filename: &rendered.filename,
        content: &rendered.content,
        notes: &rendered.notes,
        settings: settings_wire(&rendered.settings),
    };
    data_of(&serde_json::to_value(wire).expect("what emit prints is always JSON"))
}

const CONTEXT_EVENTS: &str = "SessionStart and UserPromptSubmit";

impl Builtin for Emit {
    fn name(&self) -> &'static str {
        "emit"
    }

    fn help(&self) -> &'static str {
        "Write what the app offers for an agent: a skill, an AGENTS.md section or a hook."
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
            .arg(
                Arg::new("target")
                    .required(true)
                    .value_parser(PossibleValuesParser::new(TARGETS))
                    .help("What to emit."),
            )
            .arg(
                Arg::new("event")
                    .long("event")
                    .value_parser(PossibleValuesParser::new(EVENTS))
                    .help(
                        "For a hook: the event. PreToolUse (the default) checks Bash commands; \
                         SessionStart and UserPromptSubmit add the text of a read command to the \
                         context.",
                    ),
            )
            .arg(Arg::new("run").long("run").help(format!(
                "For {CONTEXT_EVENTS}: the read command to run, one that only reads and takes \
                 no arguments."
            )))
            .arg(Arg::new("matcher").long("matcher").help(
                "For SessionStart: the sources to run on (startup, resume, clear, compact, fork), \
                 joined by |. The default is every source.",
            ))
            .arg(
                Arg::new("max_chars")
                    .long("max-chars")
                    .value_parser(value_parser!(i64))
                    .allow_negative_numbers(true)
                    .help(format!(
                        "For {CONTEXT_EVENTS}: the most characters of the text to add (the \
                         default is {}).",
                        crate::adapter::emit::DEFAULT_MAX_CHARS
                    )),
            )
    }

    fn plan(&self, context: &BuiltinContext, matches: &ArgMatches) -> Result<Plan, ErrorInfo> {
        let target = matches
            .get_one::<String>("target")
            .cloned()
            .unwrap_or_default();
        let event = matches.get_one::<String>("event").cloned();
        let run = matches.get_one::<String>("run").cloned();
        let matcher = matches.get_one::<String>("matcher").cloned();
        let max_chars = matches.get_one::<i64>("max_chars").copied();
        let context = context.clone();
        let execute = executor(move |_actor, _at, _records| {
            let contract = context.contract();
            let request = emit_request(
                &contract,
                &target,
                event.as_deref(),
                run.as_deref(),
                matcher.as_deref(),
                max_chars,
            );
            let rendered = match request {
                Ok(EmitRequest::Skill) => render_skill(&contract),
                Ok(EmitRequest::Agents) => render_agents(&contract),
                Ok(EmitRequest::Hook(hook)) => render_hook(&contract, &hook),
                Err(problem) => {
                    return Exec::Failed(FailedRun::new(
                        problem_info(&problem),
                        1,
                        Data::default(),
                        "",
                    ));
                }
            };
            let data = emitted_data(&target, &rendered);
            Exec::Done(Done::new(rendered.notes, data))
        });
        Ok(Plan::sound(execute))
    }
}
