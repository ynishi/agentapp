//! The built-in commands every app has: `init`, `status`, `guide`, `schema`,
//! `audit` and `emit`.
//!
//! A built-in is declared like an app command (a name, a help sentence and
//! clap arguments), so its arguments are read by the same parser and described
//! by the same `CommandSpec`. Instead of `execute` it has `plan`, which turns
//! the parsed arguments into a `Plan`: the executor that `run` calls under the
//! ledger lock, and how the run uses the ledger (the ledger is created first,
//! or read raw with the verification of its chain). A built-in is never tied to a
//! transition, so it never changes a subject's state, and an app may not take
//! its name. The list below is the one place the names are written: the
//! unknown-command line, `--help` and the reserved names are made from it.

mod audit;
mod emit;
mod guide;
mod init;
mod schema;
mod status;

use clap::{ArgMatches, Command as ClapCommand};

use crate::adapter::contract::{AppContract, CommandSpec, Launch, Role, app_contract, declare};
use crate::app::run::{Executor, LedgerUse, RawExecutor};
use crate::domain::machine::Machine;
use crate::domain::outcome::ErrorInfo;

/// What a built-in may look at: the app's machine and commands, where it was
/// started, and the app version.
#[derive(Clone, Debug)]
pub struct BuiltinContext {
    pub machine: &'static Machine,
    /// The app's commands, not the built-ins.
    pub specs: Vec<CommandSpec>,
    /// The built-in commands, by name.
    pub builtin_specs: Vec<CommandSpec>,
    pub launch: Launch,
    pub app_version: String,
    pub package: String,
    /// What the app is, in one line.
    pub summary: String,
}

impl BuiltinContext {
    /// The app's contract, assembled from what this context holds.
    pub fn contract(&self) -> AppContract {
        app_contract(
            &self.package,
            &self.summary,
            self.machine,
            &self.specs,
            &self.builtin_specs,
            &self.launch,
        )
    }
}

/// What a built-in decided to do: the executor, and how the run uses the ledger.
pub enum Plan {
    /// A run that uses the ledger as `ledger` says.
    Run {
        execute: Executor<'static>,
        ledger: LedgerUse,
    },
    /// A run that reads the ledger raw and is told whether its chain holds.
    Raw { execute: RawExecutor<'static> },
}

impl Plan {
    /// A plan for a run on a sound ledger, which is how most built-ins run.
    pub fn sound(execute: Executor<'static>) -> Plan {
        Plan::Run {
            execute,
            ledger: LedgerUse::Sound,
        }
    }

    /// A plan for a run that makes the ledger first (`init`).
    pub fn creating(execute: Executor<'static>) -> Plan {
        Plan::Run {
            execute,
            ledger: LedgerUse::Create,
        }
    }
}

pub trait Builtin {
    fn name(&self) -> &'static str;

    /// What the command does, in one sentence.
    fn help(&self) -> &'static str;

    /// `Reads` for a command that says it only reads, otherwise `Plain`.
    fn role(&self) -> Role {
        Role::Plain
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command
    }

    /// Turn the parsed arguments into a plan. An error is a run that could not
    /// be started: the arguments were read but do not make sense together.
    fn plan(&self, context: &BuiltinContext, matches: &ArgMatches) -> Result<Plan, ErrorInfo>;
}

/// Every built-in, by name.
pub fn builtins() -> Vec<Box<dyn Builtin>> {
    vec![
        Box::new(audit::Audit),
        Box::new(emit::Emit),
        Box::new(guide::Guide),
        Box::new(init::Init),
        Box::new(schema::Schema),
        Box::new(status::Status),
    ]
}

/// The names of the built-ins, in name order.
pub fn builtin_names() -> Vec<&'static str> {
    builtins().iter().map(|builtin| builtin.name()).collect()
}

/// A built-in's clap declaration.
pub fn declared(builtin: &dyn Builtin) -> ClapCommand {
    declare(builtin.name(), builtin.help(), |built| builtin.args(built))
}

/// The `CommandSpec` of every built-in, by name.
pub fn builtin_specs() -> Vec<CommandSpec> {
    builtins()
        .iter()
        .map(|builtin| {
            CommandSpec::of(
                builtin.name(),
                builtin.help(),
                &declared(builtin.as_ref()),
                builtin.role(),
            )
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_built_ins_are_listed_by_name_and_say_which_only_read() {
        assert_eq!(
            builtin_names(),
            ["audit", "emit", "guide", "init", "schema", "status"]
        );
        let specs = builtin_specs();
        let reads: Vec<&str> = specs
            .iter()
            .filter(|spec| matches!(spec.role, Role::Reads))
            .map(|spec| spec.name.as_str())
            .collect();
        assert_eq!(reads, ["audit", "guide", "schema", "status"]);
        assert!(specs.iter().all(|spec| spec.transition().is_none()));
    }
}
