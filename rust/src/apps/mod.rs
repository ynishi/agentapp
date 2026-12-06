//! Sample apps built on the framework, and the one entry point their programs share.

pub mod plan;
pub mod viewpoint;

use std::process::ExitCode;

use anyhow::Result;

use crate::adapter::actor_setting::SettingActor;
use crate::adapter::cli::{self, AppSpec};
use crate::adapter::clock::SystemClock;
use crate::adapter::ledger_file::FileLedger;
use crate::adapter::ledger_line::Sha256Codec;
use crate::adapter::version::CrateVersion;
use crate::app::ports::{ACTOR_VAR, Ports};

/// The entry point of an app's program: read the command line, the actor
/// setting and the current directory, build the ports, run one command, print
/// its envelope. The environment and the directory are read here and nowhere else.
///
/// The state is kept in the directory named after the app, inside the state
/// directory `.agentapp` of the current directory.
pub fn run_main(app: Result<AppSpec>) -> ExitCode {
    let app = match app {
        Ok(app) => app,
        Err(error) => {
            eprintln!("the app is declared wrongly: {error:#}");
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
