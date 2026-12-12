//! The scaffold program: `agentapp new <app>` writes a new app, and
//! `agentapp add <command>` adds a command to one.
//!
//! It prints one JSON object: `status` (`ok` or `failed`), the `files` written,
//! and the `next` step in one line. The exit code is 0, 1 when the request is
//! refused (nothing is overwritten), and 2 when the arguments are wrong.

use std::path::PathBuf;
use std::process::ExitCode;

use agentapp::adapter::builtin::builtin_names;
use agentapp::adapter::scaffold_fs::StdScaffoldFs;
use agentapp::app::scaffold::request::{AppName, CommandName, Takes, TransitionName};
use agentapp::app::scaffold::{AddCommand, NewApp, Written, add_command, new_app};
use anyhow::Result;
use clap::{Arg, ArgAction, ArgGroup, ArgMatches, Command};
use serde_json::json;

/// The framework's crate: where this program was built from.
const FRAMEWORK: &str = env!("CARGO_MANIFEST_DIR");

fn cli() -> Command {
    let path = |name: &'static str, value_name: &'static str, help: &'static str| {
        Arg::new(name)
            .long(name)
            .value_name(value_name)
            .value_parser(clap::value_parser!(PathBuf))
            .help(help)
    };
    Command::new("agentapp")
        .about("Write a new agentapp app, or add a command to one.")
        .subcommand_required(true)
        .arg_required_else_help(true)
        .subcommand(
            Command::new("new")
                .about("Write a new app: a standalone bin crate in DIR/<app>.")
                .arg(Arg::new("app").required(true).help("The name of the app."))
                .arg(path("dir", "DIR", "Where to write the app (default: the current directory)."))
                .arg(path(
                    "framework",
                    "PATH",
                    "The agentapp crate the app depends on (default: the one this program was built from).",
                )),
        )
        .subcommand(
            Command::new("add")
                .about("Add a command to an app: its file, its `mod` line and its entry.")
                .arg(Arg::new("command").required(true).help("The name of the command."))
                .arg(
                    Arg::new("creates")
                        .long("creates")
                        .value_name("T")
                        .help("The command creates a subject by the transition T (a variant name, such as New)."),
                )
                .arg(
                    Arg::new("moves")
                        .long("moves")
                        .value_name("T")
                        .help("The command moves a subject by the transition T (a variant name, such as Finish)."),
                )
                .arg(
                    Arg::new("reads")
                        .long("reads")
                        .action(ArgAction::SetTrue)
                        .help("The command takes no transition and only reads."),
                )
                .group(
                    ArgGroup::new("takes")
                        .args(["creates", "moves", "reads"])
                        .required(true),
                )
                .arg(path("dir", "APPDIR", "The app to add it to (default: the current directory).")),
        )
}

fn dir_of(matches: &ArgMatches) -> PathBuf {
    matches
        .get_one::<PathBuf>("dir")
        .cloned()
        .unwrap_or_else(|| PathBuf::from("."))
}

fn run_new(matches: &ArgMatches) -> Result<Written> {
    let framework = match matches.get_one::<PathBuf>("framework") {
        Some(path) => std::path::absolute(path)?,
        None => PathBuf::from(FRAMEWORK),
    };
    let request = NewApp {
        name: AppName::parse(
            matches.get_one::<String>("app").map_or("", String::as_str),
            &builtin_names(),
        )?,
        dir: dir_of(matches),
        framework,
    };
    new_app(&StdScaffoldFs, &request)
}

fn run_add(matches: &ArgMatches) -> Result<Written> {
    let takes = if let Some(transition) = matches.get_one::<String>("creates") {
        Takes::Creates(TransitionName::parse(transition)?)
    } else if let Some(transition) = matches.get_one::<String>("moves") {
        Takes::Moves(TransitionName::parse(transition)?)
    } else {
        Takes::Reads
    };
    let request = AddCommand {
        name: CommandName::parse(
            matches
                .get_one::<String>("command")
                .map_or("", String::as_str),
            &builtin_names(),
        )?,
        takes,
        app_dir: dir_of(matches),
    };
    add_command(&StdScaffoldFs, &request)
}

fn main() -> ExitCode {
    // A clap error is the bad arguments: it prints itself and exits with 2.
    let matches = cli().try_get_matches().unwrap_or_else(|error| error.exit());
    let result = match matches.subcommand() {
        Some(("new", matches)) => run_new(matches),
        Some(("add", matches)) => run_add(matches),
        _ => unreachable!("a subcommand is required"),
    };
    let (report, code) = match result {
        Ok(written) => (
            json!({
                "status": "ok",
                "files": written.files.iter().map(|path| path.display().to_string()).collect::<Vec<_>>(),
                "next": written.next,
            }),
            0,
        ),
        Err(error) => (
            json!({
                "status": "failed",
                "files": [],
                "error": format!("{error:#}"),
                "next": "fix the request named in `error`, then run it again",
            }),
            1,
        ),
    };
    println!("{report}");
    ExitCode::from(code)
}
