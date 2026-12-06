//! emit: what an app offers, written for the agent that will use it (skill,
//! AGENTS.md, hook).
//!
//! Everything here reads an `AppContract` and returns text. It does not touch
//! the file system, the environment or the clock, and it writes nothing; the
//! `emit` built-in only prints what this module renders.
//!
//! Three targets, one source:
//!
//! - `render_skill`: a Claude Code skill (`SKILL.md`).
//! - `render_agents`: a section to paste into `AGENTS.md`.
//! - `render_hook`: a Claude Code hook, a standalone Python script. It is one
//!   of two kinds. The guard (`PreToolUse`) is a check; the context hook
//!   (`SessionStart` or `UserPromptSubmit`) runs a read command of the app and
//!   adds its text to the agent's context.
//!
//! The skill and the section share one body (`text`). The guard's rules come
//! from `hook_rules` (which commands only a person may run, where the entry
//! script is), and the context hook's from `Context` (which command to run,
//! where and how long). The script of a hook is a file of its own, not built
//! here: only the JSON of its rules is put into it. It is a Python script
//! because a hook is a small program that Claude Code starts, whatever language
//! the app is written in, and it uses the standard library only.
//!
//! Which kind of thing to emit, from which options, is decided once, by
//! `emit_request` (`request`): it answers an `EmitRequest` or an `EmitProblem`,
//! and `problem_info` words the problem. A `Rendered` also carries the entry of
//! `settings.json` that registers the script (`settings`).

mod hook;
mod python;
mod request;
mod text;

pub use hook::{HookCommand, HookRules, hand_off_reason, hook_rules, render_hook};
pub use request::{
    Context, ContextEvent, EVENTS, EmitProblem, EmitRequest, HookEventName, HookTarget,
    NotReadable, ReadCommand, SessionSource, SessionSources, TARGETS, Target, emit_request,
    problem_info,
};
pub use text::{render_agents, render_skill};

/// The most characters of a skill's description.
pub const SKILL_DESCRIPTION_MAX: usize = 1024;
/// The longest name of a skill.
pub const SKILL_NAME_MAX: usize = 64;
/// The guard's file name; a context hook's name comes from its event.
pub const HOOK_FILENAME: &str = "agentapp_hook.py";

/// The context hook. `HOOK_TIMEOUT` is how long its script waits for the read
/// command (seconds); the timeout in `settings.json` is a little longer, so the
/// script ends first and says why. Both come from here.
pub const HOOK_TIMEOUT: u32 = 8;
pub const SETTINGS_TIMEOUT: u32 = HOOK_TIMEOUT + 2;
/// Claude Code caps what a hook adds to the context at 10000 characters.
pub const DEFAULT_MAX_CHARS: i64 = 10000;
/// The end of a text that was cut.
pub const TRUNCATED: &str = "\n[truncated]";
/// Room for the cut-off mark and one character of the text.
pub const MIN_MAX_CHARS: i64 = TRUNCATED.len() as i64 + 1;
/// The name a context hook runs the read command as: `ai:hook`.
pub const HOOK_ACTOR_NAME: &str = "hook";
/// The tool the guard looks at.
pub const GUARD_MATCHER: &str = "Bash";

const TAKE_CONTENT: &str = "emit prints one JSON envelope and writes no file; take the content \
     of the file from it with `jq -r .data.content`.";

const SAME_NAME: &str = "A project with more than one agentapp app has the same file name from \
     each: save each under a name of its own and change the file name in the command of its \
     settings entry to match. ";

/// The `hooks` entry of `settings.json` that runs a script. `matcher` is
/// `None` when the entry has none (the event takes none, or every source is
/// wanted).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SettingsFragment {
    pub event: String,
    pub matcher: Option<String>,
    pub command: String,
    pub timeout: u32,
}

/// How `settings.json` is told about what was emitted.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Settings {
    /// The thing emitted is not a hook, so there is nothing to register.
    NoSettings,
    Fragment(SettingsFragment),
}

/// One thing emitted: the name to save it under, its text, where it goes, and
/// how `settings.json` is told about it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Rendered {
    pub filename: String,
    pub content: String,
    pub notes: String,
    pub settings: Settings,
}

fn settings_command(filename: &str) -> String {
    format!("python3 \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/{filename}")
}
