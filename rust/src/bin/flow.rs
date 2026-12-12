//! The flow program: `flow <step>`, run from the project root, where `flow.toml` is.

use std::process::ExitCode;
use std::rc::Rc;

use agentapp::flow::adapter::flow_file;
use agentapp::flow::adapter::process::ProcessRunner;
use agentapp::flow::adapter::version::FlowVersion;
use agentapp::flow::application;
use agentapp::flow::config::Config;

fn main() -> ExitCode {
    let config = match Config::load() {
        Ok(config) => config,
        Err(error) => {
            eprintln!("{error:#}");
            return ExitCode::from(2);
        }
    };
    if config.nested() {
        eprintln!(
            "flow was started by the program of a step: the ledger is locked until that step ends, so this run would wait for it. Call flow from outside the step."
        );
        return ExitCode::from(2);
    }
    let loaded = match flow_file::read(config.flow_file()) {
        Ok(loaded) => loaded,
        Err(error) => {
            eprintln!("{error:#}");
            return ExitCode::from(2);
        }
    };
    let runner = Rc::new(ProcessRunner::new(config.root()));
    let version = FlowVersion::new(&loaded.digest);
    agentapp::entry::run_with(
        application::app(&loaded.def, runner),
        config.settings(),
        &version,
    )
}
