//! flow: the scripts a project already has, run by name and guarded by a state machine.
//!
//! A flow file (`flow.toml` in the project root) names the steps: which state
//! each one moves a subject from and to, who may take it, and the program it
//! starts. `flow <step>` takes a step: a step that is not allowed now, or not
//! for this actor, is refused before its program starts, and the answer lists
//! the steps that are allowed. A program that ends with 0 is recorded as the
//! transition; any other end is recorded as a failed run and the state stays.
//!
//! Nothing moves a subject on its own: a person or an agent takes each step.
//! The built-in commands (`init`, `status`, `guide`, `emit`, `audit`, `schema`)
//! are the framework's.
//!
//! The layout is an app's: `models` (the declaration and its rules),
//! `application` (the machine and the commands made from it), `port` (what a
//! step needs from outside), `adapter` (the flow file, the child process, the
//! version) and `config` (the one place that reads the environment).
//!
//! The words after a step (and its subject) are passed to its program as they
//! are, with two exceptions that are the command line's own: `--help` or `-h`
//! as the first of them shows the step's usage, and a `--` as the first of them
//! is dropped. So `flow build R-1 -- --help` passes `--help` to the program.
//!
//! What it does not do:
//! - It does not stop a script from being run directly.
//! - It runs a step's program while the ledger lock is held: other runs of the
//!   same flow wait for a long step. It has no timeout and no retry.
//! - A step with no `to` is open to every actor: only a step that changes a
//!   state says who may take it.
//! - A program that ended with 0 has done its work even when recording the
//!   step then fails (a full disk, say): the run is unusable and the state
//!   stays, so the step is taken again.
//! - The state is kept in the directory named after the flow, inside the
//!   project root's state directory: a flow named as another app of the same
//!   root would share that app's ledger.

pub mod adapter;
pub mod application;
pub mod config;
pub mod models;
pub mod port;
