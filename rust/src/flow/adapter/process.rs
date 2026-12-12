//! ScriptRunner adapter: a step's program as a child process.
//!
//! The program runs in the project root, with no shell and no standard input.
//! Its standard output is collected (it becomes the envelope's `text`); its
//! standard error is the caller's, so a long step shows its progress.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use anyhow::{Context, Result};

use crate::app::ports::ACTOR_VAR;
use crate::flow::port::{
    RUNNING_VAR, STATE_VAR, STEP_VAR, SUBJECT_VAR, ScriptCall, ScriptEnd, ScriptRunner,
};

pub struct ProcessRunner {
    root: PathBuf,
}

impl ProcessRunner {
    pub fn new(root: PathBuf) -> ProcessRunner {
        ProcessRunner { root }
    }

    /// A first word with a `/` is a file of the project: it is read from the
    /// root. Any other first word is a program found as the system finds one.
    fn program(&self, word: &str) -> PathBuf {
        if word.contains('/') && Path::new(word).is_relative() {
            self.root.join(word)
        } else {
            PathBuf::from(word)
        }
    }
}

impl ScriptRunner for ProcessRunner {
    fn run(&self, call: &ScriptCall) -> Result<ScriptEnd> {
        let words = call.program.words();
        let program = self.program(&words[0]);
        let mut command = Command::new(&program);
        command
            .args(&words[1..])
            .args(&call.args)
            .current_dir(&self.root)
            .env(ACTOR_VAR, &call.actor)
            .env(STEP_VAR, &call.step)
            .env(RUNNING_VAR, "1")
            .env_remove(SUBJECT_VAR)
            .env_remove(STATE_VAR)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        if let Some(subject) = &call.subject {
            command.env(SUBJECT_VAR, subject);
        }
        if let Some(state) = &call.state {
            command.env(STATE_VAR, state);
        }
        let output = command
            .output()
            .with_context(|| format!("{}", program.display()))?;
        Ok(ScriptEnd {
            code: output.status.code(),
            stdout: String::from_utf8_lossy(&output.stdout).into_owned(),
        })
    }
}
