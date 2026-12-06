//! The scaffold against the disk: a new app is written into a fresh directory,
//! a command is added to it, and a request that must be refused writes nothing.
//! The generated crate is not compiled here.

use std::fs;
use std::path::{Path, PathBuf};

use agentapp::adapter::builtin::builtin_names;
use agentapp::adapter::scaffold_fs::StdScaffoldFs;
use agentapp::app::scaffold::request::{AppName, CommandName, Takes, TransitionName};
use agentapp::app::scaffold::{AddCommand, MARKER, NewApp, add_command, new_app};

const SCRATCH: &str = env!("CARGO_TARGET_TMPDIR");

/// An empty directory of the test's own.
fn fresh(name: &str) -> PathBuf {
    let dir = Path::new(SCRATCH).join(name);
    if dir.exists() {
        fs::remove_dir_all(&dir).unwrap();
    }
    fs::create_dir_all(&dir).unwrap();
    dir
}

fn app_name(text: &str) -> AppName {
    AppName::parse(text, &builtin_names()).unwrap()
}

fn command_name(text: &str) -> CommandName {
    CommandName::parse(text, &builtin_names()).unwrap()
}

fn written_new(dir: &Path, name: &str) -> PathBuf {
    let request = NewApp {
        name: app_name(name),
        dir: dir.to_path_buf(),
        framework: PathBuf::from(env!("CARGO_MANIFEST_DIR")),
    };
    new_app(&StdScaffoldFs, &request).unwrap();
    dir.join(name)
}

#[test]
fn a_new_app_is_written_as_the_layout_says() {
    let dir = fresh("scaffold_new");
    let app = written_new(&dir, "demo");
    for file in [
        "Cargo.toml",
        "src/main.rs",
        "src/config.rs",
        "src/models/mod.rs",
        "src/models/machine.rs",
        "src/application/mod.rs",
        "src/application/new.rs",
        "src/port.rs",
        "src/adapter/mod.rs",
    ] {
        assert!(app.join(file).is_file(), "{file}");
    }
    let manifest = fs::read_to_string(app.join("Cargo.toml")).unwrap();
    assert!(manifest.contains("name = \"demo\""));
    assert!(manifest.contains("\n[workspace]\n"));
    assert!(manifest.contains(&format!("path = \"{}\"", env!("CARGO_MANIFEST_DIR"))));
    let module = fs::read_to_string(app.join("src/application/mod.rs")).unwrap();
    assert!(module.contains(MARKER));
}

#[test]
fn a_command_is_added_with_its_file_its_mod_line_and_its_entry() {
    let dir = fresh("scaffold_add");
    let app = written_new(&dir, "demo");
    let request = AddCommand {
        name: command_name("finish"),
        takes: Takes::Moves(TransitionName::parse("Finish").unwrap()),
        app_dir: app.clone(),
    };
    add_command(&StdScaffoldFs, &request).unwrap();
    let file = fs::read_to_string(app.join("src/application/finish.rs")).unwrap();
    assert!(file.contains("Transition::Finish.rule()"));
    let module = fs::read_to_string(app.join("src/application/mod.rs")).unwrap();
    let lines: Vec<&str> = module.lines().map(str::trim).collect();
    let at = |text: &str| lines.iter().position(|line| *line == text).unwrap();
    assert_eq!(at("mod finish;"), at("mod new;") + 1);
    assert_eq!(at("Box::new(finish::Finish),") + 1, at(MARKER));
}

#[test]
fn a_request_that_must_be_refused_changes_nothing() {
    let dir = fresh("scaffold_refused");
    let app = written_new(&dir, "demo");
    let module_before = fs::read_to_string(app.join("src/application/mod.rs")).unwrap();
    let request = AddCommand {
        name: command_name("new"),
        takes: Takes::Reads,
        app_dir: app.clone(),
    };
    assert!(add_command(&StdScaffoldFs, &request).is_err());
    assert_eq!(
        fs::read_to_string(app.join("src/application/mod.rs")).unwrap(),
        module_before
    );
    let again = NewApp {
        name: app_name("demo"),
        dir: dir.clone(),
        framework: PathBuf::from(env!("CARGO_MANIFEST_DIR")),
    };
    assert!(new_app(&StdScaffoldFs, &again).is_err());
    // A name that is not good is refused before any request is made.
    assert!(AppName::parse("audit", &builtin_names()).is_err());
    assert!(CommandName::parse("Bad-Name", &builtin_names()).is_err());
}
