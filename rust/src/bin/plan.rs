//! The plan program: `plan <command>`, run from the project root.

use std::process::ExitCode;

use agentapp::apps::plan::{application, config::Config};

fn main() -> ExitCode {
    let config = match Config::load() {
        Ok(config) => config,
        Err(error) => {
            eprintln!("{error:#}");
            return ExitCode::from(2);
        }
    };
    agentapp::entry::run(application::app(), config.settings())
}
