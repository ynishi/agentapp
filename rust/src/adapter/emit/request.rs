//! What is asked of `emit`, and the one place that decides it from the options.
//!
//! `emit_request` answers an `EmitRequest` or an `EmitProblem`, and
//! `problem_info` words the problem. Every option is `None` when it was not
//! given, so a given one is told from a default; the defaults are put in here.

use std::collections::BTreeSet;
use std::path::PathBuf;

use crate::adapter::contract::{AppContract, Launch};
use crate::domain::outcome::ErrorInfo;

use super::python::repr;
use super::{DEFAULT_MAX_CHARS, GUARD_MATCHER, MIN_MAX_CHARS, TRUNCATED};

/// The command line's choices for `target`.
pub const TARGETS: [&str; 3] = ["skill", "agents", "hook"];
/// The command line's choices for `--event`.
pub const EVENTS: [&str; 3] = ["PreToolUse", "SessionStart", "UserPromptSubmit"];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Target {
    Skill,
    Agents,
    Hook,
}

impl Target {
    fn parse(text: &str) -> Option<Target> {
        match text {
            "skill" => Some(Target::Skill),
            "agents" => Some(Target::Agents),
            "hook" => Some(Target::Hook),
            _ => None,
        }
    }

    fn as_str(self) -> &'static str {
        match self {
            Target::Skill => "skill",
            Target::Agents => "agents",
            Target::Hook => "hook",
        }
    }
}

/// Claude Code's names of the events a hook runs on.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum HookEventName {
    PreToolUse,
    SessionStart,
    UserPromptSubmit,
}

impl HookEventName {
    pub fn as_str(self) -> &'static str {
        match self {
            HookEventName::PreToolUse => "PreToolUse",
            HookEventName::SessionStart => "SessionStart",
            HookEventName::UserPromptSubmit => "UserPromptSubmit",
        }
    }

    fn parse(text: &str) -> Option<HookEventName> {
        [
            HookEventName::PreToolUse,
            HookEventName::SessionStart,
            HookEventName::UserPromptSubmit,
        ]
        .into_iter()
        .find(|name| name.as_str() == text)
    }
}

/// How a session started: the values of a `SessionStart` matcher.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum SessionSource {
    Startup,
    Resume,
    Clear,
    Compact,
    Fork,
}

const SESSION_SOURCES: [SessionSource; 5] = [
    SessionSource::Startup,
    SessionSource::Resume,
    SessionSource::Clear,
    SessionSource::Compact,
    SessionSource::Fork,
];

impl SessionSource {
    pub fn as_str(self) -> &'static str {
        match self {
            SessionSource::Startup => "startup",
            SessionSource::Resume => "resume",
            SessionSource::Clear => "clear",
            SessionSource::Compact => "compact",
            SessionSource::Fork => "fork",
        }
    }

    fn parse(text: &str) -> Option<SessionSource> {
        SESSION_SOURCES
            .into_iter()
            .find(|source| source.as_str() == text)
    }
}

/// The sources a `SessionStart` hook runs for.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SessionSources {
    /// Every source.
    Any,
    /// Some of them: at least one, not all (that is `Any`).
    Only(BTreeSet<SessionSource>),
}

/// The event a context hook runs on.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ContextEvent {
    SessionStart(SessionSources),
    /// Runs on every prompt: the event takes no matcher.
    PromptSubmit,
}

impl ContextEvent {
    /// Claude Code's name of the event (`hookEventName`).
    pub fn name(&self) -> &'static str {
        match self {
            ContextEvent::SessionStart(_) => HookEventName::SessionStart.as_str(),
            ContextEvent::PromptSubmit => HookEventName::UserPromptSubmit.as_str(),
        }
    }

    /// The matcher of the settings entry: `None` for none; else the sources,
    /// in name order, joined by `|`.
    pub fn matcher(&self) -> Option<String> {
        match self {
            ContextEvent::SessionStart(SessionSources::Only(members)) => {
                let mut names: Vec<&str> = members.iter().map(|source| source.as_str()).collect();
                names.sort_unstable();
                Some(names.join("|"))
            }
            ContextEvent::SessionStart(SessionSources::Any) | ContextEvent::PromptSubmit => None,
        }
    }

    /// Whether the command is told the source of the session.
    pub fn passes_source(&self) -> bool {
        matches!(self, ContextEvent::SessionStart(_))
    }
}

/// A command a hook may run: one that says it only reads and needs no
/// arguments. Made by `read_command` only.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ReadCommand {
    name: String,
}

impl ReadCommand {
    pub fn name(&self) -> &str {
        &self.name
    }
}

/// A hook that runs `read` from `root` (through `program`, the words that
/// start the app) and adds its text to the context, cut to `max_chars`.
/// Made by `context_request` only, so `max_chars` is never below
/// `MIN_MAX_CHARS`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Context {
    on: ContextEvent,
    read: ReadCommand,
    program: Vec<String>,
    root: PathBuf,
    max_chars: i64,
}

impl Context {
    pub fn on(&self) -> &ContextEvent {
        &self.on
    }
    pub fn read(&self) -> &ReadCommand {
        &self.read
    }
    pub fn program(&self) -> &[String] {
        &self.program
    }
    pub fn root(&self) -> &PathBuf {
        &self.root
    }
    pub fn max_chars(&self) -> i64 {
        self.max_chars
    }
}

/// A kind of hook.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum HookTarget {
    /// The `PreToolUse` hook that checks Bash commands.
    Guard,
    Context(Context),
}

/// What to emit.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum EmitRequest {
    Skill,
    Agents,
    Hook(HookTarget),
}

/// Why a command cannot be run by a hook.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum NotReadable {
    /// Neither the app nor the built-ins that only read have a command of this name.
    NoSuchCommand(String),
    /// The command exists but does not say it only reads.
    NotDeclaredReads(String),
    /// The command only reads, but it must be given arguments, and a hook gives none.
    NeedsArguments { name: String, params: Vec<String> },
}

/// Why a request cannot be made. Each is one row of the problems `emit_request` finds.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum EmitProblem {
    /// A target or an event that is not one of the choices: the command line
    /// stops it first, so it comes only from code that calls the command.
    NotAChoice {
        option: &'static str,
        value: String,
        choices: &'static [&'static str],
    },
    HookOptionWithoutHook {
        target: Target,
        options: Vec<&'static str>,
    },
    GuardTakesNoOptions {
        options: Vec<&'static str>,
    },
    ContextNeedsRun {
        event: &'static str,
    },
    CannotRun(NotReadable),
    NoLaunchForContext,
    PromptTakesNoMatcher,
    BadSessionMatcher {
        matcher: String,
    },
    MaxCharsTooSmall {
        max_chars: i64,
    },
}

/// The command of `name` that a hook may run: one that says it only reads and
/// needs no arguments.
///
/// This is the one place that decides it, and `emit_request` is its only
/// caller. The app's commands are looked at first, then the built-ins that only
/// read (an app may not take a built-in's name, so the two do not overlap).
fn read_command(contract: &AppContract, name: &str) -> Result<ReadCommand, NotReadable> {
    for found in contract.others.iter().chain(&contract.builtin_reads) {
        if found.name != name {
            continue;
        }
        if !found.reads {
            return Err(NotReadable::NotDeclaredReads(name.to_string()));
        }
        // The words hold only what must be given.
        if !found.line.words.is_empty() {
            let params = found
                .line
                .params
                .iter()
                .filter(|param| param.required())
                .map(|param| param.name().to_string())
                .collect();
            return Err(NotReadable::NeedsArguments {
                name: name.to_string(),
                params,
            });
        }
        return Ok(ReadCommand {
            name: name.to_string(),
        });
    }
    Err(NotReadable::NoSuchCommand(name.to_string()))
}

/// The flags of the options that were given.
fn named(options: &[(&'static str, bool)]) -> Vec<&'static str> {
    options
        .iter()
        .filter(|(_, given)| *given)
        .map(|(flag, _)| *flag)
        .collect()
}

/// The sources a `SessionStart` matcher names, parsed once; none, or all of
/// them, is any.
fn session_start_on(matcher: Option<&str>) -> Result<ContextEvent, EmitProblem> {
    let Some(matcher) = matcher else {
        return Ok(ContextEvent::SessionStart(SessionSources::Any));
    };
    let members: Option<BTreeSet<SessionSource>> =
        matcher.split('|').map(SessionSource::parse).collect();
    match members {
        None => Err(EmitProblem::BadSessionMatcher {
            matcher: matcher.to_string(),
        }),
        Some(members) if members.len() == SESSION_SOURCES.len() => {
            Ok(ContextEvent::SessionStart(SessionSources::Any))
        }
        Some(members) => Ok(ContextEvent::SessionStart(SessionSources::Only(members))),
    }
}

/// What to emit for the options of the command line, or why it cannot be made.
///
/// This is the one place that decides it. `target` and `event` are the strings
/// of the command line, parsed here once. Problems are found in this order: an
/// option for another kind of thing, the matcher, the command to run, where the
/// app was started, the limit.
pub fn emit_request(
    contract: &AppContract,
    target: &str,
    event: Option<&str>,
    run: Option<&str>,
    matcher: Option<&str>,
    max_chars: Option<i64>,
) -> Result<EmitRequest, EmitProblem> {
    let Some(kind) = Target::parse(target) else {
        return Err(EmitProblem::NotAChoice {
            option: "target",
            value: target.to_string(),
            choices: &TARGETS,
        });
    };
    let event = match event {
        None => None,
        Some(text) => match HookEventName::parse(text) {
            Some(name) => Some(name),
            None => {
                return Err(EmitProblem::NotAChoice {
                    option: "--event",
                    value: text.to_string(),
                    choices: &EVENTS,
                });
            }
        },
    };
    let given = named(&[
        ("--event", event.is_some()),
        ("--run", run.is_some()),
        ("--matcher", matcher.is_some()),
        ("--max-chars", max_chars.is_some()),
    ]);
    match kind {
        Target::Skill if given.is_empty() => Ok(EmitRequest::Skill),
        Target::Agents if given.is_empty() => Ok(EmitRequest::Agents),
        Target::Skill | Target::Agents => Err(EmitProblem::HookOptionWithoutHook {
            target: kind,
            options: given,
        }),
        Target::Hook => hook_request(contract, event, run, matcher, max_chars),
    }
}

fn hook_request(
    contract: &AppContract,
    event: Option<HookEventName>,
    run: Option<&str>,
    matcher: Option<&str>,
    max_chars: Option<i64>,
) -> Result<EmitRequest, EmitProblem> {
    let on = match event.unwrap_or(HookEventName::PreToolUse) {
        HookEventName::PreToolUse => {
            let given = named(&[
                ("--run", run.is_some()),
                ("--matcher", matcher.is_some()),
                ("--max-chars", max_chars.is_some()),
            ]);
            return if given.is_empty() {
                Ok(EmitRequest::Hook(HookTarget::Guard))
            } else {
                Err(EmitProblem::GuardTakesNoOptions { options: given })
            };
        }
        HookEventName::SessionStart => session_start_on(matcher)?,
        HookEventName::UserPromptSubmit => match matcher {
            None => ContextEvent::PromptSubmit,
            Some(_) => return Err(EmitProblem::PromptTakesNoMatcher),
        },
    };
    context_request(contract, on, run, max_chars)
}

fn context_request(
    contract: &AppContract,
    on: ContextEvent,
    run: Option<&str>,
    max_chars: Option<i64>,
) -> Result<EmitRequest, EmitProblem> {
    let Some(run) = run else {
        return Err(EmitProblem::ContextNeedsRun { event: on.name() });
    };
    let read = read_command(contract, run).map_err(EmitProblem::CannotRun)?;
    let Launch::Launched { program, root } = &contract.launch else {
        return Err(EmitProblem::NoLaunchForContext);
    };
    let limit = max_chars.unwrap_or(DEFAULT_MAX_CHARS);
    if limit < MIN_MAX_CHARS {
        return Err(EmitProblem::MaxCharsTooSmall { max_chars: limit });
    }
    Ok(EmitRequest::Hook(HookTarget::Context(Context {
        on,
        read,
        program: program.clone(),
        root: root.clone(),
        max_chars: limit,
    })))
}

/// `a`, `a and b`, `a, b and c`; empty for no items.
pub fn listed(items: &[String]) -> String {
    match items {
        [] => String::new(),
        [only] => only.clone(),
        [init @ .., last] => format!("{} and {last}", init.join(", ")),
    }
}

fn listed_strs(items: &[&str]) -> String {
    listed(
        &items
            .iter()
            .map(|item| item.to_string())
            .collect::<Vec<_>>(),
    )
}

/// The words for a problem: what it is, why, and how to fix it. The one place they are written.
pub fn problem_info(problem: &EmitProblem) -> ErrorInfo {
    let session_start = HookEventName::SessionStart.as_str();
    let prompt_submit = HookEventName::UserPromptSubmit.as_str();
    match problem {
        EmitProblem::NotAChoice {
            option,
            value,
            choices,
        } => ErrorInfo::new(
            format!("{option} {} is not one of the choices", repr(value)),
            format!("it is one of {}", listed_strs(choices)),
            format!("give one of {}", listed_strs(choices)),
        ),
        EmitProblem::HookOptionWithoutHook { target, options } => ErrorInfo::new(
            format!("emit {} takes no {}", target.as_str(), listed_strs(options)),
            "those options are for a hook",
            format!(
                "leave them out, or emit a hook: emit hook --event {session_start} --run <command>"
            ),
        ),
        EmitProblem::GuardTakesNoOptions { options } => ErrorInfo::new(
            format!(
                "the {} hook takes no {}",
                HookEventName::PreToolUse.as_str(),
                listed_strs(options)
            ),
            format!("it checks {GUARD_MATCHER} commands and runs no command of the app"),
            format!("leave them out, or choose --event {session_start} or --event {prompt_submit}"),
        ),
        EmitProblem::ContextNeedsRun { event } => ErrorInfo::new(
            format!("a {event} hook needs --run"),
            "it adds the text of one read command to the context, and none was named",
            format!(
                "name a command that only reads and takes no arguments, for example \
                 --event {event} --run status"
            ),
        ),
        EmitProblem::CannotRun(NotReadable::NoSuchCommand(name)) => ErrorInfo::new(
            format!("a hook cannot run '{name}'"),
            "neither the app nor the built-in commands that only read have a command of that name",
            "name one of them: the commands of the app that only read have reads true in guide",
        ),
        EmitProblem::CannotRun(NotReadable::NotDeclaredReads(name)) => ErrorInfo::new(
            format!("a hook cannot run '{name}'"),
            "the command does not say it only reads",
            "if it only reads, give it the role Reads; otherwise name another command",
        ),
        EmitProblem::CannotRun(NotReadable::NeedsArguments { name, params }) => ErrorInfo::new(
            format!("a hook cannot run '{name}'"),
            format!(
                "it needs {}, and a hook gives a command no arguments",
                listed(params)
            ),
            "name a read command that needs no arguments, or write one",
        ),
        EmitProblem::NoLaunchForContext => ErrorInfo::new(
            "a context hook cannot be made without the entry script",
            "the hook runs the app from its project root through its entry script, and this run \
             was not started from it",
            "run emit through the app's entry script, from the project root",
        ),
        EmitProblem::PromptTakesNoMatcher => ErrorInfo::new(
            format!("a {prompt_submit} hook takes no --matcher"),
            "Claude Code runs it for every prompt",
            "leave --matcher out",
        ),
        EmitProblem::BadSessionMatcher { matcher } => {
            let example = format!(
                "{}|{}",
                SessionSource::Startup.as_str(),
                SessionSource::Resume.as_str()
            );
            let sources: Vec<&str> = SESSION_SOURCES.iter().map(|s| s.as_str()).collect();
            ErrorInfo::new(
                format!(
                    "--matcher {} is not a list of session sources",
                    repr(matcher)
                ),
                format!(
                    "for {session_start} it is some of {}, joined by |",
                    listed_strs(&sources)
                ),
                format!("for example --matcher '{example}'"),
            )
        }
        EmitProblem::MaxCharsTooSmall { max_chars } => ErrorInfo::new(
            format!("--max-chars {max_chars} is too small"),
            format!(
                "a text that is cut ends with a mark of {} characters, so the limit is at least {MIN_MAX_CHARS}",
                TRUNCATED.chars().count()
            ),
            format!("give {MIN_MAX_CHARS} or more (the default is {DEFAULT_MAX_CHARS})"),
        ),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::adapter::builtin::builtin_specs;
    use crate::adapter::contract::app_contract;
    use crate::apps::plan;

    fn contract(launch: &Launch) -> AppContract {
        let app = plan::app().unwrap();
        app_contract(
            app.package(),
            app.summary(),
            app.machine(),
            &app.specs(),
            &builtin_specs(),
            launch,
        )
    }

    fn launch() -> Launch {
        Launch::Launched {
            program: vec!["python3".to_string(), "/sample/manage.py".to_string()],
            root: PathBuf::from("/sample"),
        }
    }

    fn problem_of(
        launch: &Launch,
        target: &str,
        event: Option<&str>,
        run: Option<&str>,
        matcher: Option<&str>,
        max_chars: Option<i64>,
    ) -> EmitProblem {
        emit_request(&contract(launch), target, event, run, matcher, max_chars).unwrap_err()
    }

    #[test]
    fn a_request_is_made_from_the_options_with_the_defaults_put_in() {
        let contract = contract(&launch());
        let guard = emit_request(&contract, "hook", None, None, None, None);
        assert_eq!(guard, Ok(EmitRequest::Hook(HookTarget::Guard)));
        let read = emit_request(
            &contract,
            "hook",
            Some("UserPromptSubmit"),
            Some("guide"),
            None,
            None,
        );
        assert_eq!(
            read,
            Ok(EmitRequest::Hook(HookTarget::Context(Context {
                on: ContextEvent::PromptSubmit,
                read: ReadCommand {
                    name: "guide".to_string()
                },
                program: vec!["python3".to_string(), "/sample/manage.py".to_string()],
                root: PathBuf::from("/sample"),
                max_chars: DEFAULT_MAX_CHARS,
            })))
        );
        // Every source is the same as none, and the sources are in name order.
        let all = "startup|resume|clear|compact|fork";
        let any = emit_request(
            &contract,
            "hook",
            Some("SessionStart"),
            Some("status"),
            Some(all),
            None,
        );
        let Ok(EmitRequest::Hook(HookTarget::Context(any))) = any else {
            panic!("expected a context hook");
        };
        assert_eq!(any.on, ContextEvent::SessionStart(SessionSources::Any));
        assert_eq!(any.on.matcher(), None);
        let some = emit_request(
            &contract,
            "hook",
            Some("SessionStart"),
            Some("status"),
            Some("resume|clear"),
            None,
        );
        let Ok(EmitRequest::Hook(HookTarget::Context(some))) = some else {
            panic!("expected a context hook");
        };
        assert_eq!(some.on.matcher(), Some("clear|resume".to_string()));
    }

    #[test]
    fn the_problems_are_found_in_their_order() {
        let known = launch();
        assert_eq!(
            problem_of(&known, "skill", None, Some("status"), None, Some(5)),
            EmitProblem::HookOptionWithoutHook {
                target: Target::Skill,
                options: vec!["--run", "--max-chars"]
            }
        );
        assert_eq!(
            problem_of(&known, "hook", None, None, Some("resume"), None),
            EmitProblem::GuardTakesNoOptions {
                options: vec!["--matcher"]
            }
        );
        assert_eq!(
            problem_of(
                &known,
                "hook",
                Some("SessionStart"),
                None,
                Some("nope"),
                None
            ),
            EmitProblem::BadSessionMatcher {
                matcher: "nope".to_string()
            }
        );
        assert_eq!(
            problem_of(
                &known,
                "hook",
                Some("UserPromptSubmit"),
                Some("status"),
                Some("resume"),
                None
            ),
            EmitProblem::PromptTakesNoMatcher
        );
        assert_eq!(
            problem_of(&known, "hook", Some("SessionStart"), None, None, None),
            EmitProblem::ContextNeedsRun {
                event: "SessionStart"
            }
        );
        assert_eq!(
            problem_of(
                &known,
                "hook",
                Some("SessionStart"),
                Some("nosuch"),
                None,
                None
            ),
            EmitProblem::CannotRun(NotReadable::NoSuchCommand("nosuch".to_string()))
        );
        // `hello` does not say it only reads; `audit` reads but needs an argument.
        assert_eq!(
            problem_of(
                &known,
                "hook",
                Some("SessionStart"),
                Some("hello"),
                None,
                None
            ),
            EmitProblem::CannotRun(NotReadable::NotDeclaredReads("hello".to_string()))
        );
        assert_eq!(
            problem_of(
                &known,
                "hook",
                Some("SessionStart"),
                Some("audit"),
                None,
                None
            ),
            EmitProblem::CannotRun(NotReadable::NeedsArguments {
                name: "audit".to_string(),
                params: vec!["action".to_string()]
            })
        );
        assert_eq!(
            problem_of(
                &Launch::NoLaunch,
                "hook",
                Some("SessionStart"),
                Some("status"),
                None,
                None
            ),
            EmitProblem::NoLaunchForContext
        );
        assert_eq!(
            problem_of(
                &known,
                "hook",
                Some("SessionStart"),
                Some("status"),
                None,
                Some(12)
            ),
            EmitProblem::MaxCharsTooSmall { max_chars: 12 }
        );
        assert!(
            emit_request(
                &contract(&known),
                "hook",
                Some("SessionStart"),
                Some("status"),
                None,
                Some(13)
            )
            .is_ok()
        );
    }

    #[test]
    fn a_problem_is_worded_with_what_why_and_fix() {
        let info = problem_info(&EmitProblem::BadSessionMatcher {
            matcher: "it's".to_string(),
        });
        assert_eq!(
            info.what(),
            "--matcher \"it's\" is not a list of session sources"
        );
        assert_eq!(
            info.why(),
            "for SessionStart it is some of startup, resume, clear, compact and fork, joined by |"
        );
        assert_eq!(info.fix(), "for example --matcher 'startup|resume'");
        let info = problem_info(&EmitProblem::MaxCharsTooSmall { max_chars: 3 });
        assert_eq!(info.what(), "--max-chars 3 is too small");
        assert_eq!(
            info.why(),
            "a text that is cut ends with a mark of 12 characters, so the limit is at least 13"
        );
        assert_eq!(info.fix(), "give 13 or more (the default is 10000)");
    }
}
