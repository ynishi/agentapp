//! The command line: argv into a `Call`, and a `Call` run into the line it prints.
//!
//! The entry holds no decisions. It resolves a command and its arguments,
//! hands a `Call` to the app's `run` (the one execution path), and prints what
//! comes back. A command is a `Command` the app declares, or a `Builtin` the
//! framework declares (`adapter::builtin`); clap reads its arguments, and a
//! failure to read them is written with argparse's words, so the envelope is
//! the same whichever implementation made it.

use anyhow::{Result, bail};
use clap::error::{ContextKind, ContextValue, ErrorKind};
use clap::{ArgMatches, Command as ClapCommand};

use crate::adapter::builtin::{
    Builtin, BuiltinContext, Plan, builtin_names, builtin_specs, builtins,
};
use crate::adapter::contract::{CommandSpec, Launch, Role, argument_problem, declare};
use crate::adapter::envelope::{dumps, to_wire};
use crate::app::ports::Ports;
use crate::app::run::{Body, Call, Change, Exec, LedgerUse, executor, run};
use crate::domain::actor::Actor;
use crate::domain::machine::{AtSubject, Ids, Machine, Rule};
use crate::domain::outcome::{ErrorInfo, exit_code};
use crate::domain::record::{Fields, Record, Scalar};

/// A command of an app. The arguments it takes are clap's; what it does is
/// `execute`. The values its transition's record keeps are read from the
/// arguments named by the rule's `keeps`, so each such name is an argument id.
pub trait Command {
    fn name(&self) -> &'static str;

    /// What the command does, in one sentence. The one text that the guide, the
    /// schema, the envelope's params and `--help` all read. Empty says nothing.
    fn help(&self) -> &'static str {
        ""
    }

    fn role(&self) -> Role;

    /// Add the command's arguments. Every argument has an id, and an argument
    /// the caller must give is `required`.
    fn args(&self, command: ClapCommand) -> ClapCommand;

    /// Run the command. `at` is the subject the run acts on, for a command
    /// tied to a transition; the command reads the subject from it only.
    fn execute(
        &self,
        matches: &ArgMatches,
        actor: &Actor,
        at: Option<&AtSubject>,
        records: &[Record],
    ) -> Exec;
}

/// An app: its name, what it is, its machine and its commands.
pub struct AppSpec {
    package: &'static str,
    summary: &'static str,
    machine: &'static Machine,
    commands: Vec<Box<dyn Command>>,
}

impl AppSpec {
    /// Refuses a declaration that does not hold together: a command name used
    /// twice or taken by a built-in, a transition that is not this machine's
    /// (or that a creating command moves, or the reverse), two commands for one
    /// transition, a subject argument the command lacks or that takes no value,
    /// and a kept name that is no argument.
    ///
    /// `summary` is one line saying what the app is.
    pub fn new(
        package: &'static str,
        summary: &'static str,
        machine: &'static Machine,
        commands: Vec<Box<dyn Command>>,
    ) -> Result<AppSpec> {
        let reserved = builtin_names();
        for (index, command) in commands.iter().enumerate() {
            let name = command.name();
            if reserved.contains(&name) {
                bail!("the command {name:?} has the name of a built-in command");
            }
            if commands[..index].iter().any(|other| other.name() == name) {
                bail!("an app names each command once; named twice: {name:?}");
            }
            let role = command.role();
            let Some(rule) = role.rule() else {
                continue;
            };
            let of_machine = machine
                .find(rule.name())
                .is_some_and(|found| std::ptr::eq(found, rule));
            if !of_machine {
                bail!(
                    "the command {name:?} takes {:?}, which is not a transition of this machine",
                    rule.name()
                );
            }
            match role {
                Role::Creates(_) if !rule.creates() => {
                    bail!(
                        "the command {name:?} creates, but {:?} moves a subject",
                        rule.name()
                    );
                }
                Role::Moves { .. } if rule.creates() => {
                    bail!(
                        "the command {name:?} moves a subject, but {:?} creates one",
                        rule.name()
                    );
                }
                _ => {}
            }
            if commands[..index].iter().any(|other| {
                other
                    .role()
                    .rule()
                    .is_some_and(|taken| taken.name() == rule.name())
            }) {
                bail!("a transition has one command; {:?} has two", rule.name());
            }
            let built = declared(command.as_ref());
            let argument = |id: &str| {
                built
                    .get_arguments()
                    .find(|arg| arg.get_id().as_str() == id)
            };
            if let Some(subject_arg) = role.subject_arg() {
                match argument(subject_arg) {
                    Some(arg) if arg.get_action().takes_values() => {}
                    _ => bail!(
                        "the command {name:?} names {subject_arg:?} as its subject argument, which is not an argument that takes a value"
                    ),
                }
            }
            for kept in rule.keeps() {
                if argument(*kept).is_none() {
                    bail!(
                        "the transition {:?} keeps {kept:?}, but the command {name:?} has no such argument",
                        rule.name()
                    );
                }
            }
        }
        Ok(AppSpec {
            package,
            summary,
            machine,
            commands,
        })
    }

    pub fn package(&self) -> &'static str {
        self.package
    }

    pub fn summary(&self) -> &'static str {
        self.summary
    }

    pub fn machine(&self) -> &'static Machine {
        self.machine
    }

    /// The app's commands as the contract reads them, by name.
    pub fn specs(&self) -> Vec<CommandSpec> {
        let mut specs: Vec<CommandSpec> = self
            .commands
            .iter()
            .map(|command| {
                CommandSpec::of(
                    command.name(),
                    command.help(),
                    &declared(command.as_ref()),
                    command.role(),
                )
            })
            .collect();
        specs.sort_by(|a, b| a.name.cmp(&b.name));
        specs
    }

    fn command(&self, name: &str) -> Option<&dyn Command> {
        self.commands
            .iter()
            .find(|command| command.name() == name)
            .map(|command| command.as_ref())
    }
}

const HELP_WORDS: [&str; 3] = ["help", "--help", "-h"];

const HELP_SENTENCES: [&str; 4] = [
    "Standard output is one JSON object; what a command writes is in its 'text'.",
    "Every run is recorded in the app's ledger, whatever its outcome.",
    "The arguments of a command are read as its usage says.",
    "There is one app: the one whose program ran.",
];

/// An app command's clap declaration.
pub fn declared(command: &dyn Command) -> ClapCommand {
    declare(command.name(), command.help(), |built| command.args(built))
}

/// What reading a command line came to.
pub enum Resolved<'a> {
    /// A call to run.
    Run(Call<'a>),
    /// Something to print, with nothing run and nothing recorded (help, version).
    Print { text: String, code: i32 },
}

/// What a command line printed and the exit code it asks for.
pub struct Execution {
    pub stdout: String,
    pub code: i32,
}

/// The four sentences, then the commands: the machine's order first, then the
/// built-in ones. Each is listed with the help its declaration gives.
fn help_text(app: &AppSpec) -> String {
    let order = |command: &dyn Command| {
        let rule = command.role().rule();
        app.machine
            .rules()
            .iter()
            .position(|other| rule.is_some_and(|rule| rule.name() == other.name()))
            .unwrap_or(app.machine.rules().len())
    };
    let mut commands: Vec<&dyn Command> = app
        .commands
        .iter()
        .map(|command| command.as_ref())
        .collect();
    commands.sort_by_key(|command| (order(*command), command.name()));
    let mut lines = vec![
        format!("usage: {} <command> [options]", app.package),
        String::new(),
    ];
    lines.extend(HELP_SENTENCES.iter().map(|line| line.to_string()));
    lines.push(String::new());
    lines.push("Commands:".to_string());
    for command in commands {
        lines.push(
            format!("  {:<12} {}", command.name(), command.help())
                .trim_end()
                .to_string(),
        );
    }
    for builtin in builtins() {
        lines.push(format!(
            "  {:<12} {} (built-in)",
            builtin.name(),
            builtin.help()
        ));
    }
    lines.join("\n")
}

fn unresolved<'a>(name: &str, args: Vec<String>, error: ErrorInfo) -> Resolved<'a> {
    Resolved::Run(Call {
        command: name.to_string(),
        args,
        body: Body::Unresolved(error),
    })
}

fn unknown_command(app: &AppSpec, name: &str) -> ErrorInfo {
    let mut known: Vec<&str> = app.commands.iter().map(|command| command.name()).collect();
    known.sort_unstable();
    known.extend(builtin_names());
    ErrorInfo::new(
        format!("unknown command '{name}'"),
        "no such command in this app",
        format!("commands: {}", known.join(", ")),
    )
}

/// An argument item as argparse names it: a positional by its id, an option by its flag.
fn argument_name(item: &str) -> String {
    item.split_whitespace()
        .next()
        .unwrap_or(item)
        .trim_matches(|c| c == '<' || c == '>')
        .to_string()
}

fn argument_names(error: &clap::Error) -> Vec<String> {
    match error.get(ContextKind::InvalidArg) {
        Some(ContextValue::Strings(items)) => {
            items.iter().map(|item| argument_name(item)).collect()
        }
        Some(ContextValue::String(item)) => vec![argument_name(item)],
        _ => Vec::new(),
    }
}

/// The value clap says it could not accept.
fn invalid_value(error: &clap::Error) -> String {
    match error.get(ContextKind::InvalidValue) {
        Some(ContextValue::String(value)) => value.clone(),
        _ => String::new(),
    }
}

/// The words of argparse's error for what clap found wrong.
fn argument_message(error: &clap::Error) -> String {
    let named = argument_names(error).join(", ");
    match error.kind() {
        ErrorKind::MissingRequiredArgument => {
            format!("the following arguments are required: {named}")
        }
        ErrorKind::UnknownArgument => {
            format!(
                "unrecognized arguments: {}",
                argument_names(error).join(" ")
            )
        }
        ErrorKind::InvalidValue => {
            let choices = match error.get(ContextKind::ValidValue) {
                Some(ContextValue::Strings(values)) => values
                    .iter()
                    .map(|value| format!("'{value}'"))
                    .collect::<Vec<_>>()
                    .join(", "),
                _ => String::new(),
            };
            format!(
                "argument {named}: invalid choice: '{}' (choose from {choices})",
                invalid_value(error)
            )
        }
        // The only typed value an argument takes is an integer.
        ErrorKind::ValueValidation => {
            format!(
                "argument {named}: invalid int value: '{}'",
                invalid_value(error)
            )
        }
        _ => {
            let text = error.to_string();
            let first = text.lines().next().unwrap_or("");
            first.strip_prefix("error: ").unwrap_or(first).to_string()
        }
    }
}

fn argument_error(name: &str, error: &clap::Error) -> ErrorInfo {
    argument_problem(name, argument_message(error))
}

fn subject_not_given(name: &str, dest: &str) -> ErrorInfo {
    ErrorInfo::new(
        format!("'{name}' needs the id of the subject it changes"),
        format!("{dest} was not given, or was empty"),
        format!("give {dest} the id of an existing subject; status lists them"),
    )
}

/// The call of a built-in command. A built-in decides how it uses the ledger
/// (`init` runs where the ledger does not exist yet, `audit verify` reads a
/// broken one), and takes no transition.
fn resolve_builtin<'a>(
    app: &AppSpec,
    builtin: &dyn Builtin,
    launch: &Launch,
    app_version: String,
    args: Vec<String>,
) -> Resolved<'a> {
    let name = builtin.name();
    let matches = match crate::adapter::builtin::declared(builtin)
        .try_get_matches_from(args.iter().cloned())
    {
        Ok(matches) => matches,
        Err(error) if error.kind() == ErrorKind::DisplayHelp => {
            return Resolved::Print {
                text: error.to_string(),
                code: 0,
            };
        }
        Err(error) => return unresolved(name, args, argument_error(name, &error)),
    };
    let context = BuiltinContext {
        machine: app.machine,
        specs: app.specs(),
        builtin_specs: builtin_specs(),
        launch: launch.clone(),
        app_version,
        package: app.package.to_string(),
        summary: app.summary.to_string(),
    };
    let body = match builtin.plan(&context, &matches) {
        Ok(Plan::Run { execute, ledger }) => Body::Plain { execute, ledger },
        Ok(Plan::Raw { execute }) => Body::Raw { execute },
        Err(error) => Body::Unresolved(error),
    };
    Resolved::Run(Call {
        command: name.to_string(),
        args,
        body,
    })
}

/// The values a transition's record keeps: each name of the rule's `keeps`
/// read from the argument of that id. `Fields::of` judges whether they may be kept.
fn kept_fields(command: &str, rule: &Rule, matches: &ArgMatches) -> Result<Fields, ErrorInfo> {
    let cannot = |why: String| {
        ErrorInfo::new(
            format!("'{command}' cannot keep its arguments"),
            why,
            "give each kept argument a scalar value (a str, int, float or bool; a float must be finite)",
        )
    };
    let mut pairs: Vec<(String, Scalar)> = Vec::new();
    for kept in rule.keeps() {
        match matches.get_one::<String>(kept) {
            Some(value) => pairs.push((kept.to_string(), Scalar::Str(value.clone()))),
            None => return Err(cannot(format!("the argument '{kept}' was not given"))),
        }
    }
    Fields::of(pairs).map_err(|error| cannot(error.to_string()))
}

/// What a command tied to a transition changes: the one place that is decided,
/// from the command's role. `None` for a command with no transition.
fn change_of(
    app: &AppSpec,
    command: &dyn Command,
    matches: &ArgMatches,
) -> Result<Option<Change>, ErrorInfo> {
    match command.role() {
        Role::Plain | Role::Reads => Ok(None),
        Role::Creates(rule) => {
            let fields = kept_fields(command.name(), rule, matches)?;
            match app.machine.ids() {
                Ids::Numbered(prefix) => Ok(Some(Change::Creates {
                    transition: rule,
                    prefix: prefix.to_string(),
                    fields,
                })),
                Ids::GivenIds => Err(ErrorInfo::new(
                    format!(
                        "'{}' creates a subject, and this machine gives new subjects no ids",
                        command.name()
                    ),
                    "naming a new subject by an argument is not implemented yet",
                    "give the machine numbered ids",
                )),
            }
        }
        Role::Moves { rule, subject_arg } => {
            let fields = kept_fields(command.name(), rule, matches)?;
            let given = matches
                .get_one::<String>(subject_arg)
                .cloned()
                .unwrap_or_default();
            if given.is_empty() {
                return Err(subject_not_given(command.name(), subject_arg));
            }
            Ok(Some(Change::Moves {
                transition: rule,
                subject: given,
                fields,
            }))
        }
    }
}

/// Read a command line (without the program name) into what to do with it.
/// `launch` says where the app was started, and `app_version` is the version
/// the run is recorded under; a built-in reads them.
pub fn resolve<'a>(
    app: &'a AppSpec,
    launch: &Launch,
    app_version: String,
    rest: &[String],
) -> Resolved<'a> {
    let Some(name) = rest.first() else {
        return Resolved::Print {
            text: help_text(app),
            code: 0,
        };
    };
    if HELP_WORDS.contains(&name.as_str()) {
        return Resolved::Print {
            text: help_text(app),
            code: 0,
        };
    }
    if name == "--version" {
        return Resolved::Print {
            text: env!("CARGO_PKG_VERSION").to_string(),
            code: 0,
        };
    }
    let args: Vec<String> = rest[1..].to_vec();
    if let Some(builtin) = builtins().iter().find(|builtin| builtin.name() == name) {
        return resolve_builtin(app, builtin.as_ref(), launch, app_version, args);
    }
    let Some(command) = app.command(name) else {
        return unresolved(name, args, unknown_command(app, name));
    };
    let matches = match declared(command).try_get_matches_from(args.iter().cloned()) {
        Ok(matches) => matches,
        Err(error) if error.kind() == ErrorKind::DisplayHelp => {
            return Resolved::Print {
                text: error.to_string(),
                code: 0,
            };
        }
        Err(error) => return unresolved(name, args, argument_error(name, &error)),
    };
    let change = change_of(app, command, &matches);
    let execute = executor(move |actor, at, records| command.execute(&matches, actor, at, records));
    let body = match change {
        Err(error) => Body::Unresolved(error),
        Ok(None) => Body::Plain {
            execute,
            ledger: LedgerUse::Sound,
        },
        Ok(Some(change)) => Body::Changing { execute, change },
    };
    Resolved::Run(Call {
        command: name.to_string(),
        args,
        body,
    })
}

/// Run one command line (without the program name) through the ports the main
/// program built, and give what it prints and its exit code. `launch` is where
/// the app was started.
pub fn execute(app: &AppSpec, ports: &Ports, launch: &Launch, argv: &[String]) -> Execution {
    match resolve(app, launch, ports.version.app_version(), argv) {
        Resolved::Print { text, code } => Execution { stdout: text, code },
        Resolved::Run(call) => {
            let outcome = run(&call, app.machine(), ports);
            Execution {
                stdout: dumps(&to_wire(&outcome, &app.specs(), launch)),
                code: exit_code(outcome.result()),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use clap::builder::PossibleValuesParser;

    use super::*;
    use crate::apps::{plan, viewpoint};

    fn matches_of(args: &[&str], build: fn(ClapCommand) -> ClapCommand) -> clap::Error {
        let command = build(ClapCommand::new("x").no_binary_name(true)).mut_args(|arg| {
            let id = arg.get_id().to_string();
            arg.value_name(id)
        });
        command
            .try_get_matches_from(args.iter().map(|arg| arg.to_string()))
            .unwrap_err()
    }

    fn with_title(command: ClapCommand) -> ClapCommand {
        command.arg(clap::Arg::new("title").required(true))
    }

    fn with_reason(command: ClapCommand) -> ClapCommand {
        command
            .arg(clap::Arg::new("plan_id").required(true))
            .arg(clap::Arg::new("reason").long("reason").required(true))
    }

    fn with_choices(command: ClapCommand) -> ClapCommand {
        command
            .arg(
                clap::Arg::new("action")
                    .required(true)
                    .value_parser(PossibleValuesParser::new(["log", "why", "verify"])),
            )
            .arg(
                clap::Arg::new("state")
                    .long("state")
                    .value_parser(PossibleValuesParser::new(["a", "b"])),
            )
            .arg(
                clap::Arg::new("tail")
                    .long("tail")
                    .value_parser(clap::value_parser!(i64)),
            )
    }

    #[test]
    fn a_missing_positional_is_named_as_argparse_names_it() {
        let error = matches_of(&[], with_title);
        assert_eq!(
            argument_message(&error),
            "the following arguments are required: title"
        );
    }

    #[test]
    fn a_missing_option_is_named_by_its_flag() {
        let error = matches_of(&["P-1"], with_reason);
        assert_eq!(
            argument_message(&error),
            "the following arguments are required: --reason"
        );
    }

    #[test]
    fn an_unknown_argument_is_unrecognized() {
        let error = matches_of(&["a", "b"], with_title);
        assert_eq!(argument_message(&error), "unrecognized arguments: b");
    }

    #[test]
    fn a_value_outside_the_choices_is_an_invalid_choice_as_argparse_says() {
        let error = matches_of(&["x"], with_choices);
        assert_eq!(
            argument_message(&error),
            "argument action: invalid choice: 'x' (choose from 'log', 'why', 'verify')"
        );
        let error = matches_of(&["log", "--state", "x"], with_choices);
        assert_eq!(
            argument_message(&error),
            "argument --state: invalid choice: 'x' (choose from 'a', 'b')"
        );
    }

    #[test]
    fn a_value_that_is_no_integer_is_an_invalid_int_as_argparse_says() {
        let error = matches_of(&["log", "--tail", "x"], with_choices);
        assert_eq!(
            argument_message(&error),
            "argument --tail: invalid int value: 'x'"
        );
    }

    #[test]
    fn help_and_the_unknown_command_list_are_made_from_the_declarations() {
        let app = viewpoint::app().unwrap();
        let help = help_text(&app);
        assert!(help.starts_with("usage: viewpoint <command> [options]\n"));
        // The machine's order first (propose, adopt, reject, revise, decline,
        // retire), then the commands that take no transition by name.
        let listed: Vec<&str> = help
            .lines()
            .skip_while(|line| *line != "Commands:")
            .skip(1)
            .filter_map(|line| line.split_whitespace().next())
            .collect();
        assert_eq!(
            listed,
            [
                "propose",
                "adopt",
                "reject",
                "revise",
                "decline",
                "retire",
                "checklist",
                "list",
                "search",
                "show",
                "stats",
                "audit",
                "emit",
                "guide",
                "init",
                "schema",
                "status"
            ]
        );
        assert!(help.contains("  init         Create the state directory of this app in the project root (safe to repeat). (built-in)"));
        assert!(help.contains("  show         Show one viewpoint: its title, state, the check in force and any check proposed."));
        let plan = plan::app().unwrap();
        assert_eq!(
            unknown_command(&plan, "nosuch").fix(),
            "commands: approve, done, hello, new, propose, reject, start, audit, emit, guide, init, schema, status"
        );
    }
}
