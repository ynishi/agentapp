//! The entry point of an app's program, shared by every app.
//!
//! An app's `main` reads its surroundings in its own `config` (the actor
//! setting, the current directory, the path of the program) and hands them over
//! as `Settings`. `run` builds the ports from them, runs the command line it was
//! given, prints the one envelope and gives the exit code. It reads neither the
//! environment, nor the current directory, nor the path of the program: only the
//! command line.

use std::path::PathBuf;
use std::process::ExitCode;

use anyhow::Result;

use crate::adapter::actor_setting::SettingActor;
use crate::adapter::cli::{self, AppSpec};
use crate::adapter::clock::SystemClock;
use crate::adapter::contract::Launch;
use crate::adapter::ledger_file::FileLedger;
use crate::adapter::ledger_line::Sha256Codec;
use crate::adapter::version::CrateVersion;
use crate::app::ports::{Ports, VersionSource};

/// What an app's `config` tells `run`.
///
/// `root` is the absolute path of the project root: the state is kept in the
/// directory named after the app, inside the state directory `.agentapp` of
/// the root. `actor` is the value of the actor setting, if it is set. `launch`
/// says where the app was started, so a line handed to a person reaches the
/// same ledger.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Settings {
    pub root: PathBuf,
    pub actor: Option<String>,
    pub launch: Launch,
}

impl Settings {
    /// The settings of a program started in `root` (the current directory),
    /// with `actor` the value of the actor setting and `program` the path of
    /// the program, if it is known. The app was launched by that program from
    /// that root; when the program is not known, no line is handed over.
    pub fn from_surroundings(
        root: PathBuf,
        actor: Option<String>,
        program: Option<PathBuf>,
    ) -> Settings {
        let launch = match program {
            Some(program) => Launch::Launched {
                program: vec![program.display().to_string()],
                root: root.clone(),
            },
            None => Launch::NoLaunch,
        };
        Settings {
            root,
            actor,
            launch,
        }
    }
}

/// Run one command of `app` from the command line, print its envelope, and give
/// its exit code. An app that is declared wrongly prints why and gives 2.
pub fn run(app: Result<AppSpec>, settings: Settings) -> ExitCode {
    run_with(app, settings, &CrateVersion)
}

/// `run`, with the version the runs are recorded under given by the caller: an
/// app whose declaration is read at run time counts it into its version.
pub fn run_with(app: Result<AppSpec>, settings: Settings, version: &dyn VersionSource) -> ExitCode {
    let app = match app {
        Ok(app) => app,
        Err(error) => {
            eprintln!("the app is declared wrongly: {error:#}");
            return ExitCode::from(2);
        }
    };
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let ledger = FileLedger::under(&settings.root, app.package());
    let actors = SettingActor::new(settings.actor);
    let ports = Ports {
        ledger: &ledger,
        clock: &SystemClock,
        version,
        actors: &actors,
        codec: &Sha256Codec,
    };
    let execution = cli::execute(&app, &ports, &settings.launch, &argv);
    println!("{}", execution.stdout);
    ExitCode::from(u8::try_from(execution.code).unwrap_or(1))
}
