//! The command line: argv into a `Call`, and a `Call` run into the line it prints.
//!
//! The entry holds no decisions. It resolves a command and its arguments,
//! hands a `Call` to the app's `run` (the one execution path), and prints what
//! comes back. A command is a `Command` the app declares; clap reads its
//! arguments, and a failure to read them is written with argparse's words, so
//! the envelope is the same whichever implementation made it.

use anyhow::{Result, bail};
use clap::error::{ContextKind, ContextValue, ErrorKind};
use clap::{ArgMatches, Command as ClapCommand};

use crate::adapter::envelope::{dumps, to_wire};
use crate::app::ports::Ports;
use crate::app::run::{Body, Call, Change, Exec, LedgerUse, executor, run};
use crate::domain::actor::Actor;
use crate::domain::machine::{AtSubject, Ids, Machine, Rule};
use crate::domain::outcome::{Data, DataValue, Done, ErrorInfo, exit_code};
use crate::domain::record::{Fields, Record, Scalar};

/// What a command does to the machine: nothing, create a subject, or move one.
/// The transition is the machine's own rule.
#[derive(Clone, Copy, Debug)]
pub enum Role {
    /// It takes no transition.
    Plain,
    /// It takes no transition and says it only reads. It runs as `Plain` does;
    /// the declaration is for the emitted hooks.
    Reads,
    /// It takes a creating transition; the run decides the new subject's id.
    Creates(&'static Rule),
    /// It takes a transition of the subject the argument `subject_arg` names.
    Moves {
        rule: &'static Rule,
        subject_arg: &'static str,
    },
}

impl Role {
    /// The transition the command takes, if it takes one.
    pub fn rule(self) -> Option<&'static Rule> {
        match self {
            Role::Plain | Role::Reads => None,
            Role::Creates(rule) | Role::Moves { rule, .. } => Some(rule),
        }
    }

    /// The id of the argument that names the subject the command moves, if any.
    pub fn subject_arg(self) -> Option<&'static str> {
        match self {
            Role::Plain | Role::Reads | Role::Creates(_) => None,
            Role::Moves { subject_arg, .. } => Some(subject_arg),
        }
    }
}

/// A command of an app. The arguments it takes are clap's; what it does is
/// `execute`. The values its transition's record keeps are read from the
/// arguments named by the rule's `keeps`, so each such name is an argument id.
pub trait Command {
    fn name(&self) -> &'static str;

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

/// An app: its name, its machine and its commands.
pub struct AppSpec {
    package: &'static str,
    machine: &'static Machine,
    commands: Vec<Box<dyn Command>>,
}

impl AppSpec {
    /// Refuses a declaration that does not hold together: a command name used
    /// twice or taken by a built-in, a transition that is not this machine's
    /// (or that a creating command moves, or the reverse), two commands for one
    /// transition, a subject argument the command lacks or that takes no value,
    /// and a kept name that is no argument.
    pub fn new(
        package: &'static str,
        machine: &'static Machine,
        commands: Vec<Box<dyn Command>>,
    ) -> Result<AppSpec> {
        for (index, command) in commands.iter().enumerate() {
            let name = command.name();
            if BUILTIN_NAMES.contains(&name) {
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
                bail!("the command {name:?} takes {:?}, which is not a transition of this machine", rule.name());
            }
            match role {
                Role::Creates(_) if !rule.creates() => {
                    bail!("the command {name:?} creates, but {:?} moves a subject", rule.name());
                }
                Role::Moves { .. } if rule.creates() => {
                    bail!("the command {name:?} moves a subject, but {:?} creates one", rule.name());
                }
                _ => {}
            }
            if commands[..index]
                .iter()
                .any(|other| other.role().rule().is_some_and(|taken| taken.name() == rule.name()))
            {
                bail!("a transition has one command; {:?} has two", rule.name());
            }
            let built = declared(command.as_ref());
            let argument = |id: &str| built.get_arguments().find(|arg| arg.get_id().as_str() == id);
            if let Some(subject_arg) = role.subject_arg() {
                match argument(subject_arg) {
                    Some(arg) if arg.get_action().takes_values() => {}
                    _ => bail!("the command {name:?} names {subject_arg:?} as its subject argument, which is not an argument that takes a value"),
                }
            }
            for kept in rule.keeps() {
                if argument(*kept).is_none() {
                    bail!("the transition {:?} keeps {kept:?}, but the command {name:?} has no such argument", rule.name());
                }
            }
        }
        Ok(AppSpec {
            package,
            machine,
            commands,
        })
    }

    pub fn package(&self) -> &'static str {
        self.package
    }

    pub fn machine(&self) -> &'static Machine {
        self.machine
    }

    fn command(&self, name: &str) -> Option<&dyn Command> {
        self.commands
            .iter()
            .find(|command| command.name() == name)
            .map(|command| command.as_ref())
    }

    /// The first command tied to `transition`.
    pub fn command_for(&self, transition: &str) -> Option<&dyn Command> {
        self.commands
            .iter()
            .find(|command| command.role().rule().is_some_and(|rule| rule.name() == transition))
            .map(|command| command.as_ref())
    }
}

/// The built-in commands every app has. Only `init` is implemented so far.
pub const BUILTIN_NAMES: [&str; 6] = ["audit", "emit", "guide", "init", "schema", "status"];

const HELP_WORDS: [&str; 3] = ["help", "--help", "-h"];

const HELP_SENTENCES: [&str; 4] = [
    "Standard output is one JSON object; what a command writes is in its 'text'.",
    "Every run is recorded in the app's ledger, whatever its outcome.",
    "The arguments of a command are read as its usage says.",
    "There is one app: the one whose program ran.",
];

/// A command's clap declaration, as the app made it: no program name in the
/// arguments, and each value named by its argument's id.
pub fn declared(command: &dyn Command) -> ClapCommand {
    command
        .args(ClapCommand::new(command.name()).no_binary_name(true))
        .mut_args(|arg| {
            let id = arg.get_id().to_string();
            arg.value_name(id)
        })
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

fn help_text(app: &AppSpec) -> String {
    let mut names: Vec<&str> = app.commands.iter().map(|command| command.name()).collect();
    names.sort_unstable();
    let mut lines = vec![format!("usage: {} <command> [options]", app.package), String::new()];
    lines.extend(HELP_SENTENCES.iter().map(|line| line.to_string()));
    lines.push(String::new());
    lines.push("Commands:".to_string());
    lines.extend(names.iter().map(|name| format!("  {name}")));
    lines.extend(BUILTIN_NAMES.iter().map(|name| format!("  {name} (built-in)")));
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
    known.extend(BUILTIN_NAMES);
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
        Some(ContextValue::Strings(items)) => items.iter().map(|item| argument_name(item)).collect(),
        Some(ContextValue::String(item)) => vec![argument_name(item)],
        _ => Vec::new(),
    }
}

/// The words of argparse's error for what clap found wrong.
fn argument_message(error: &clap::Error) -> String {
    match error.kind() {
        ErrorKind::MissingRequiredArgument => format!(
            "the following arguments are required: {}",
            argument_names(error).join(", ")
        ),
        ErrorKind::UnknownArgument => {
            format!("unrecognized arguments: {}", argument_names(error).join(" "))
        }
        _ => {
            let text = error.to_string();
            let first = text.lines().next().unwrap_or("");
            first.strip_prefix("error: ").unwrap_or(first).to_string()
        }
    }
}

fn argument_error(name: &str, error: &clap::Error) -> ErrorInfo {
    ErrorInfo::new(
        format!("the arguments of '{name}' are wrong"),
        argument_message(error),
        format!("run '{name} --help' to see the arguments"),
    )
}

fn subject_not_given(name: &str, dest: &str) -> ErrorInfo {
    ErrorInfo::new(
        format!("'{name}' needs the id of the subject it changes"),
        format!("{dest} was not given, or was empty"),
        format!("give {dest} the id of an existing subject; status lists them"),
    )
}

/// The call of a built-in command. `init` runs where the ledger does not exist yet.
fn builtin<'a>(app: &AppSpec, name: &str, args: Vec<String>) -> Resolved<'a> {
    let init_args = ClapCommand::new("init").no_binary_name(true);
    if name != "init" {
        return unresolved(
            name,
            args,
            ErrorInfo::new(
                format!("'{name}' is not implemented yet"),
                "this prototype implements only the init built-in command",
                "use init, or a command of the app",
            ),
        );
    }
    if let Err(error) = init_args.try_get_matches_from(args.iter().cloned()) {
        if error.kind() == ErrorKind::DisplayHelp {
            return Resolved::Print {
                text: error.to_string(),
                code: 0,
            };
        }
        return unresolved(name, args, argument_error(name, &error));
    }
    let package = app.package;
    let execute = executor(move |_actor, _at, records| {
        let created = records.is_empty();
        let text = if created {
            format!("initialized the state of {package}")
        } else {
            format!("{package} was already initialized; nothing changed")
        };
        let data = Data::of([
            ("app", DataValue::Scalar(Scalar::Str(package.to_string()))),
            ("created", DataValue::Scalar(Scalar::Bool(created))),
        ]);
        Exec::Done(Done::new(text, data))
    });
    Resolved::Run(Call {
        command: name.to_string(),
        args,
        body: Body::Plain {
            execute,
            ledger: LedgerUse::Create,
        },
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
pub fn resolve<'a>(app: &'a AppSpec, rest: &[String]) -> Resolved<'a> {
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
    if BUILTIN_NAMES.contains(&name.as_str()) {
        return builtin(app, name, args);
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
/// program built, and give what it prints and its exit code.
pub fn execute(app: &AppSpec, ports: &Ports, argv: &[String]) -> Execution {
    match resolve(app, argv) {
        Resolved::Print { text, code } => Execution { stdout: text, code },
        Resolved::Run(call) => {
            let outcome = run(&call, app.machine(), ports);
            Execution {
                stdout: dumps(&to_wire(&outcome, app)),
                code: exit_code(outcome.result()),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
}
