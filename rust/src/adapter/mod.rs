//! The adapters: the stored form of a record, the ledger file, the envelope a
//! run prints, the command line, and the clock, version and actor settings.

pub mod actor_setting;
pub mod cli;
pub mod clock;
pub mod envelope;
pub mod ledger_file;
pub mod ledger_line;
pub mod version;
