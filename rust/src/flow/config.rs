//! The config of the flow program: the only place of it that reads the
//! environment, the current directory and the path of the program.

use std::path::PathBuf;

use anyhow::{Context, Result};

use crate::app::ports::ACTOR_VAR;
use crate::entry::Settings;
use crate::flow::port::RUNNING_VAR;

/// The name of the flow file. It is in the project root, so the root a step's
/// program runs in, the root the state is kept under and the root a line
/// handed to a person names are one directory.
const FLOW_FILE: &str = "flow.toml";

pub struct Config {
    root: PathBuf,
    actor: Option<String>,
    program: Option<PathBuf>,
    flow_file: PathBuf,
    nested: bool,
}

impl Config {
    pub fn load() -> Result<Config> {
        let root = std::env::current_dir().context("cannot read the current directory")?;
        let flow_file = root.join(FLOW_FILE);
        Ok(Config {
            root,
            actor: std::env::var(ACTOR_VAR).ok(),
            program: std::env::current_exe().ok(),
            flow_file,
            nested: std::env::var_os(RUNNING_VAR).is_some(),
        })
    }

    /// The project root: where the programs of the steps run, and where the state is kept.
    pub fn root(&self) -> PathBuf {
        self.root.clone()
    }

    pub fn flow_file(&self) -> &PathBuf {
        &self.flow_file
    }

    /// True when this program was started by the program of a step.
    pub fn nested(&self) -> bool {
        self.nested
    }

    /// What the framework's entry needs, made from what was read.
    pub fn settings(&self) -> Settings {
        Settings::from_surroundings(self.root.clone(), self.actor.clone(), self.program.clone())
    }
}
