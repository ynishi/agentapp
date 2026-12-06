//! The adapters: the stored form of a record, the ledger file, the envelope a
//! run prints, the command line and the built-in commands, the contract of an
//! app, and the clock, version and actor settings.

pub mod actor_setting;
pub mod builtin;
pub mod cli;
pub mod clock;
pub mod contract;
pub mod emit;
pub mod envelope;
pub mod ledger_file;
pub mod ledger_line;
pub mod scaffold_fs;
pub mod version;
