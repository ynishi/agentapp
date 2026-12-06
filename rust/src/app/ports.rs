//! Ports: what the use cases need from the outside world (R5).
//!
//! The ledger port offers one exclusive transaction in which the caller reads
//! all records, decides, and appends. Everything else is a plain value source.

use std::fmt;

use anyhow::Result;

use crate::app::chain::RecordCodec;
use crate::domain::actor::Actor;
use crate::domain::outcome::Outcome;
use crate::domain::record::Record;

/// Why the ledger could not be used. `run` branches on it, so it is an enum.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum LedgerError {
    /// The ledger does not exist (`init` has not run, or the file was removed).
    /// Distinct from an empty ledger, which exists and has no records.
    Missing,
    /// A ledger line cannot be read as a record. It is never dropped (R14).
    Broken { line: usize, reason: String },
    /// The ledger could not be opened, read or written.
    Io(String),
}

impl fmt::Display for LedgerError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            LedgerError::Missing => write!(f, "the ledger does not exist"),
            LedgerError::Broken { line, reason } => {
                write!(f, "ledger line {line} is unreadable: {reason}")
            }
            LedgerError::Io(detail) => write!(f, "{detail}"),
        }
    }
}

impl std::error::Error for LedgerError {}

/// What the caller may do inside one transaction.
pub trait LedgerHandle {
    /// All records, oldest first. `Broken` names the first line that is not one.
    fn records(&mut self) -> Result<Vec<Record>, LedgerError>;

    /// Add one record durably. `Broken` if the tail is damaged.
    fn append(&mut self, record: &Record) -> Result<(), LedgerError>;
}

pub trait LedgerStore {
    /// True when the ledger exists (it may be empty).
    fn exists(&self) -> bool;

    /// Create the directory and an empty ledger; do nothing if present.
    fn create(&self) -> Result<(), LedgerError>;

    /// Hold the exclusive lock for the whole call of `work`, and give what it
    /// gives. `Missing` when the ledger does not exist.
    fn transact(
        &self,
        work: &mut dyn FnMut(&mut dyn LedgerHandle) -> Result<Outcome, LedgerError>,
    ) -> Result<Outcome, LedgerError>;
}

pub trait Clock {
    /// UTC time as an ISO-8601 string.
    fn now(&self) -> String;
}

pub trait VersionSource {
    /// The version of the framework and the app.
    fn app_version(&self) -> String;
}

/// The environment variable that says who is running. The main program reads
/// it and hands the value to the actor source.
pub const ACTOR_VAR: &str = "AGENTAPP_ACTOR";

pub trait ActorSource {
    /// Who is running. An error when the setting is malformed.
    fn actor(&self) -> Result<Actor>;
}

/// The ports `run` needs. They are borrowed: the caller builds the adapters.
/// `codec` hashes a record, which is defined over its stored form.
pub struct Ports<'a> {
    pub ledger: &'a dyn LedgerStore,
    pub clock: &'a dyn Clock,
    pub version: &'a dyn VersionSource,
    pub actors: &'a dyn ActorSource,
    pub codec: &'a dyn RecordCodec,
}
