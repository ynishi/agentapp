//! emit: the name is kept, and its declaration is here, so that an app cannot
//! take it and the schema and the help list it. What it writes for an agent is
//! not implemented yet: a run of it is unusable.

use clap::builder::PossibleValuesParser;
use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::builtin::{Builtin, BuiltinContext, Plan};
use crate::app::run::{Exec, executor};
use crate::domain::outcome::ErrorInfo;

pub struct Emit;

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
                    .value_parser(PossibleValuesParser::new(["skill", "agents", "hook"]))
                    .help("What to emit."),
            )
            .arg(Arg::new("event").long("event").help(
                "For a hook: the event. PreToolUse (the default) checks Bash commands; \
                 SessionStart and UserPromptSubmit add the text of a read command to the context.",
            ))
            .arg(Arg::new("run").long("run").help(
                "For SessionStart and UserPromptSubmit: the read command to run, one that only \
                 reads and takes no arguments.",
            ))
            .arg(Arg::new("matcher").long("matcher").help(
                "For SessionStart: the sources to run on (startup, resume, clear, compact, fork), \
                 joined by |. The default is every source.",
            ))
            .arg(Arg::new("max_chars").long("max-chars").help(
                "For SessionStart and UserPromptSubmit: the most characters of the text to add \
                 (the default is 10000).",
            ))
    }

    fn plan(&self, _context: &BuiltinContext, _matches: &ArgMatches) -> Result<Plan, ErrorInfo> {
        let execute = executor(|_actor, _at, _records| {
            Exec::Unusable(ErrorInfo::new(
                "'emit' is not implemented yet",
                "this prototype does not write what an app offers for an agent",
                "use init, status, guide, schema, audit, or a command of the app",
            ))
        });
        Ok(Plan::sound(execute))
    }
}
