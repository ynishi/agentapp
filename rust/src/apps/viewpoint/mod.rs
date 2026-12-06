//! The second sample app: review viewpoints that an AI proposes and a human puts in force.
//!
//! Run it from the project root: the state is kept in the directory `viewpoint`
//! inside the state directory `.agentapp` of the current directory.
//!
//! The layout is the one `agentapp new` writes: `models` (the machine and the
//! views that read it), `application` (the commands), `port` (what the commands
//! need from outside), `adapter` (the implementations of the ports) and `config`
//! (the one place that reads the environment).

pub mod adapter;
pub mod application;
pub mod config;
pub mod models;
pub mod port;

pub use application::app;
pub use models::{machine, views};
