//! The config of the viewpoint app: the only place of the app that reads the
//! environment, the current directory and the path of the program. `main` loads
//! it once and hands `settings()` to `entry::run`.

use std::path::PathBuf;

use anyhow::{Context, Result};

use crate::app::ports::ACTOR_VAR;
use crate::entry::Settings;

/// What the surroundings say: the project root (the current directory), the
/// actor setting, and the path of the program, if it is known.
pub struct Config {
    root: PathBuf,
    actor: Option<String>,
    program: Option<PathBuf>,
}

impl Config {
    pub fn load() -> Result<Config> {
        let root = std::env::current_dir().context("cannot read the current directory")?;
        Ok(Config {
            root,
            actor: std::env::var(ACTOR_VAR).ok(),
            program: std::env::current_exe().ok(),
        })
    }

    /// What the framework's entry needs, made from what was read.
    pub fn settings(&self) -> Settings {
        Settings::from_surroundings(self.root.clone(), self.actor.clone(), self.program.clone())
    }
}
