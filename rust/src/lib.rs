//! A command-line framework for AI agents: the AI uses the commands, and a human signs off (Rust prototype)
//!
//! The crate has three layers. `domain` holds the rules and values and uses
//! only the standard library and anyhow. `app` holds the use cases and the
//! ports they need. `adapter` holds the stored form of a record and everything
//! that touches bytes, and the command line. `apps` holds sample apps.

pub mod adapter;
pub mod app;
pub mod apps;
pub mod domain;
