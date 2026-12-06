//! The viewpoint program: `viewpoint <command>`, run from the project root.

fn main() -> std::process::ExitCode {
    agentapp::apps::run_main(agentapp::apps::viewpoint::app())
}
