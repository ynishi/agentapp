//! Sample apps built on the framework, and the one entry point their programs share.

pub mod plan;
pub mod viewpoint;

use std::process::ExitCode;

use anyhow::Result;

use crate::adapter::actor_setting::SettingActor;
use crate::adapter::cli::{self, AppSpec};
use crate::adapter::clock::SystemClock;
use crate::adapter::contract::Launch;
use crate::adapter::ledger_file::FileLedger;
use crate::adapter::ledger_line::Sha256Codec;
use crate::adapter::version::CrateVersion;
use crate::app::ports::{ACTOR_VAR, Ports};

/// The entry point of an app's program: read the command line, the actor
/// setting, the current directory and the path of the program itself, build the
/// ports and the launch, run one command, print its envelope. The environment,
/// the directory and the program's path are read here and nowhere else.
///
/// The state is kept in the directory named after the app, inside the state
/// directory `.agentapp` of the current directory. The launch says where the
/// app was started: the program that ran, and that directory as the root, so a
/// line handed to a person reaches the same ledger.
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
    // Where the program is is not always known; then no line is handed over.
    let launch = match std::env::current_exe() {
        Ok(program) => Launch::Launched {
            program: vec![program.display().to_string()],
            root: root.clone(),
        },
        Err(_) => Launch::NoLaunch,
    };
    let execution = cli::execute(&app, &ports, &launch, &argv);
    println!("{}", execution.stdout);
    ExitCode::from(u8::try_from(execution.code).unwrap_or(1))
}
