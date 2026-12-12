//! A command-line framework for AI agents: the AI uses the commands, and a human signs off (Rust prototype)
//!
//! The crate has three layers. `domain` holds the rules and values and uses
//! only the standard library and anyhow. `app` holds the use cases and the
//! ports they need. `adapter` holds the stored form of a record and everything
//! that touches bytes, and the command line. `entry` is what an app's `main`
//! calls, and `kit` is what the writers of its commands use. `apps` holds sample
//! apps, each in the layout `agentapp new` writes. `flow` is an app whose
//! machine is read from a file at run time: it runs the scripts a project
//! already has.

pub mod adapter;
pub mod app;
pub mod apps;
pub mod domain;
pub mod entry;
pub mod flow;
pub mod kit;
