//! The sample app: plans that are proposed, approved by a human, started and finished.
//!
//! Run it from the project root: the state is kept in the directory `plan`
//! inside the state directory `.agentapp` of the current directory.

pub mod commands;
pub mod machine;

use std::process::ExitCode;

use anyhow::Result;

use crate::adapter::actor_setting::SettingActor;
use crate::adapter::cli::{self, AppSpec};
use crate::adapter::clock::SystemClock;
use crate::adapter::ledger_file::FileLedger;
use crate::adapter::ledger_line::Sha256Codec;
use crate::adapter::version::CrateVersion;
use crate::app::ports::{ACTOR_VAR, Ports};
use commands::{Decide, Hello, Move, New};
use machine::Transition;

/// The plan app: its machine and its seven commands. An error if the
/// declaration does not hold together.
pub fn app() -> Result<AppSpec> {
    AppSpec::new(
        "plan",
        machine::machine(),
        vec![
            Box::new(New),
            Box::new(Move::new("propose", Transition::Propose)),
            Box::new(Decide::new("approve", Transition::Approve)),
            Box::new(Decide::new("reject", Transition::Reject)),
            Box::new(Move::new("start", Transition::Start)),
            Box::new(Move::new("done", Transition::Done)),
            Box::new(Hello),
        ],
    )
}

/// The entry point of the plan program: read the command line, the actor
/// setting and the current directory, build the ports, run one command, print
/// its envelope.
pub fn main() -> ExitCode {
    let app = match app() {
        Ok(app) => app,
        Err(error) => {
            eprintln!("the plan app is declared wrongly: {error:#}");
            return ExitCode::from(2);
        }
    };
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let root = match std::env::current_dir() {
        Ok(root) => root,
        Err(error) => {
            eprintln!("cannot read the current directory: {error}");
            return ExitCode::from(2);
        }
    };
    let ledger = FileLedger::under(&root, app.package());
    let actors = SettingActor::new(std::env::var(ACTOR_VAR).ok());
    let ports = Ports {
        ledger: &ledger,
        clock: &SystemClock,
        version: &CrateVersion,
        actors: &actors,
        codec: &Sha256Codec,
    };
    let execution = cli::execute(&app, &ports, &argv);
    println!("{}", execution.stdout);
    ExitCode::from(u8::try_from(execution.code).unwrap_or(1))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_plan_declaration_holds_together() {
        let app = app().unwrap();
        assert_eq!(app.package(), "plan");
    }
}
