//! The scaffold: write a new app, or add a command to one.
//!
//! `new_app` writes the files of a standalone app crate; `add_command` writes
//! the file of one command and puts its `mod` line and its entry into
//! `application/mod.rs`. Both write only new files, never over one that exists,
//! and look at everything they would touch before they write anything. What
//! they write is in `templates`; the files themselves are reached through
//! `ScaffoldFs`.

pub mod request;
pub mod templates;

use std::path::{Path, PathBuf};

use anyhow::{Result, bail};

use request::{AppName, CommandName, Takes, camel};
use templates::{CREATES, MOVES, NEW_FILES, READS, Values, cargo_toml, fill};

/// The line of `application/mod.rs` above which a new command's entry goes.
pub const MARKER: &str = "// agentapp:commands (add a command above this line)";

/// The files the scaffold reads and writes.
pub trait ScaffoldFs {
    fn exists(&self, path: &Path) -> bool;

    fn read(&self, path: &Path) -> Result<String>;

    /// Write a file that does not exist yet, with the directories above it.
    /// An error if it exists.
    fn write_new(&self, path: &Path, content: &str) -> Result<()>;

    /// Replace the content of a file that exists.
    fn replace(&self, path: &Path, content: &str) -> Result<()>;
}

/// A new app: its name, the directory it goes under (it is written to
/// `dir/<name>`) and the path of the framework's crate.
pub struct NewApp {
    pub name: AppName,
    pub dir: PathBuf,
    pub framework: PathBuf,
}

/// A new command for the app in `app_dir`.
pub struct AddCommand {
    pub name: CommandName,
    pub takes: Takes,
    pub app_dir: PathBuf,
}

/// What was written: the files, and the next step in one line.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Written {
    pub files: Vec<PathBuf>,
    pub next: String,
}

/// Write a new app. An error, with nothing written, if any of its files exists.
pub fn new_app(fs: &dyn ScaffoldFs, request: &NewApp) -> Result<Written> {
    let app = request.name.as_str();
    let root = request.dir.join(app);
    let values = Values {
        app,
        command: "new",
        transition: "New",
    };
    let mut files = vec![(root.join("Cargo.toml"), cargo_toml(app, &request.framework))];
    for (relative, template) in NEW_FILES {
        files.push((root.join(relative), fill(template, &values)));
    }
    files.push((root.join("src/application/new.rs"), fill(CREATES, &values)));
    for (path, _) in &files {
        if fs.exists(path) {
            bail!("{} exists already; nothing is overwritten", path.display());
        }
    }
    for (path, content) in &files {
        fs.write_new(path, content)?;
    }
    Ok(Written {
        files: files.into_iter().map(|(path, _)| path).collect(),
        next: format!(
            "cd {root} && cargo build; then add a command: agentapp add <command> (--creates T | --moves T | --reads) --dir {root}",
            root = root.display()
        ),
    })
}

/// Add a command to an app: its file, its `mod` line and its entry. An error,
/// with nothing written, if the file exists, the app has no marker to add above,
/// or the command is declared already.
pub fn add_command(fs: &dyn ScaffoldFs, request: &AddCommand) -> Result<Written> {
    let name = request.name.as_str();
    let application = request.app_dir.join("src/application");
    let module = application.join("mod.rs");
    let file = application.join(format!("{name}.rs"));
    if !fs.exists(&module) {
        bail!(
            "{} does not exist: the directory is not an app that `agentapp new` wrote",
            module.display()
        );
    }
    if fs.exists(&file) {
        bail!("{} exists already; nothing is overwritten", file.display());
    }
    let entry = format!("Box::new({name}::{}),", camel(name));
    let module_text = insert_command(&fs.read(&module)?, name, &entry)?;
    let values = Values {
        app: "",
        command: name,
        transition: request.takes.transition().unwrap_or(""),
    };
    let template = match request.takes {
        Takes::Creates(_) => CREATES,
        Takes::Moves(_) => MOVES,
        Takes::Reads => READS,
    };
    fs.write_new(&file, &fill(template, &values))?;
    fs.replace(&module, &module_text)?;
    Ok(Written {
        next: format!(
            "write the arguments and what {name} does in {}, then build the app",
            file.display()
        ),
        files: vec![file, module],
    })
}

/// `source` (the text of `application/mod.rs`) with `mod <command>;` after its
/// last `mod` line and `entry` above the marker, in the marker's indentation.
fn insert_command(source: &str, command: &str, entry: &str) -> Result<String> {
    let lines: Vec<&str> = source.lines().collect();
    let Some(marker) = lines.iter().position(|line| line.trim() == MARKER) else {
        bail!(
            "the marker line is missing from application/mod.rs; add `{MARKER}` after the last command of app()"
        );
    };
    let declaration = format!("mod {command};");
    if lines.iter().any(|line| line.trim() == declaration) {
        bail!("application/mod.rs declares `{declaration}` already");
    }
    let is_mod_line = |line: &&str| {
        (line.starts_with("mod ") || line.starts_with("pub mod ")) && line.ends_with(';')
    };
    let Some(last_mod) = lines.iter().rposition(|line| is_mod_line(line)) else {
        bail!("application/mod.rs has no `mod` line to put `{declaration}` after");
    };
    let indent: String = lines[marker]
        .chars()
        .take_while(|c| c.is_whitespace())
        .collect();
    let mut out: Vec<String> = Vec::new();
    for (index, line) in lines.iter().enumerate() {
        if index == marker {
            out.push(format!("{indent}{entry}"));
        }
        out.push(line.to_string());
        if index == last_mod {
            out.push(declaration.clone());
        }
    }
    let mut text = out.join("\n");
    if source.ends_with('\n') {
        text.push('\n');
    }
    Ok(text)
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;
    use std::collections::BTreeMap;

    use super::*;

    /// The files in memory.
    #[derive(Default)]
    struct MemFs {
        files: RefCell<BTreeMap<PathBuf, String>>,
    }

    impl MemFs {
        fn get(&self, path: &str) -> String {
            self.files.borrow()[Path::new(path)].clone()
        }

        fn names(&self) -> Vec<String> {
            self.files
                .borrow()
                .keys()
                .map(|path| path.display().to_string())
                .collect()
        }
    }

    impl ScaffoldFs for MemFs {
        fn exists(&self, path: &Path) -> bool {
            self.files.borrow().contains_key(path)
        }

        fn read(&self, path: &Path) -> Result<String> {
            match self.files.borrow().get(path) {
                Some(text) => Ok(text.clone()),
                None => bail!("{} does not exist", path.display()),
            }
        }

        fn write_new(&self, path: &Path, content: &str) -> Result<()> {
            if self.exists(path) {
                bail!("{} exists", path.display());
            }
            self.files
                .borrow_mut()
                .insert(path.to_path_buf(), content.to_string());
            Ok(())
        }

        fn replace(&self, path: &Path, content: &str) -> Result<()> {
            if !self.exists(path) {
                bail!("{} does not exist", path.display());
            }
            self.files
                .borrow_mut()
                .insert(path.to_path_buf(), content.to_string());
            Ok(())
        }
    }

    fn new_request(name: &str) -> NewApp {
        NewApp {
            name: AppName::parse(name, &[]).unwrap(),
            dir: PathBuf::from("/work"),
            framework: PathBuf::from("/framework"),
        }
    }

    fn transition(name: &str) -> request::TransitionName {
        request::TransitionName::parse(name).unwrap()
    }

    fn add_request(name: &str, takes: Takes) -> AddCommand {
        AddCommand {
            name: CommandName::parse(name, &[]).unwrap(),
            takes,
            app_dir: PathBuf::from("/work/demo"),
        }
    }

    fn fs_with_app() -> MemFs {
        let fs = MemFs::default();
        new_app(&fs, &new_request("demo")).unwrap();
        fs
    }

    #[test]
    fn a_new_app_is_written_with_every_file_filled() {
        let fs = MemFs::default();
        let written = new_app(&fs, &new_request("demo")).unwrap();
        assert_eq!(written.files.len(), 9);
        assert_eq!(fs.names().len(), 9);
        assert!(fs.get("/work/demo/Cargo.toml").contains("name = \"demo\""));
        assert!(
            fs.get("/work/demo/src/application/mod.rs")
                .contains("\"demo\",")
        );
        let new = fs.get("/work/demo/src/application/new.rs");
        assert!(new.contains("pub struct New;"));
        assert!(new.contains("Transition::New.rule()"));
        assert!(written.next.contains("/work/demo"));
        for name in fs.names() {
            assert!(!fs.get(&name).contains("{{"), "{name}");
        }
    }

    #[test]
    fn a_new_app_over_an_existing_file_writes_nothing() {
        let fs = MemFs::default();
        fs.write_new(Path::new("/work/demo/src/port.rs"), "mine")
            .unwrap();
        let error = new_app(&fs, &new_request("demo")).unwrap_err();
        assert!(error.to_string().contains("port.rs"));
        assert_eq!(fs.names(), ["/work/demo/src/port.rs"]);
        assert_eq!(fs.get("/work/demo/src/port.rs"), "mine");
    }

    #[test]
    fn a_command_is_added_above_the_marker_and_after_the_last_mod_line() {
        let fs = fs_with_app();
        let written = add_command(
            &fs,
            &add_request("finish", Takes::Moves(transition("Finish"))),
        )
        .unwrap();
        assert_eq!(written.files.len(), 2);
        let module = fs.get("/work/demo/src/application/mod.rs");
        let lines: Vec<&str> = module.lines().collect();
        let at = |text: &str| lines.iter().position(|line| line.trim() == text).unwrap();
        assert_eq!(at("mod finish;"), at("mod new;") + 1);
        assert_eq!(at("Box::new(finish::Finish),") + 1, at(MARKER));
        assert_eq!(
            at("Box::new(new::New),") + 1,
            at("Box::new(finish::Finish),")
        );
        assert!(lines[at(MARKER)].starts_with("            //"));
        assert!(lines[at("Box::new(finish::Finish),")].starts_with("            Box"));
        assert!(module.ends_with("}\n"));
        let file = fs.get("/work/demo/src/application/finish.rs");
        assert!(file.contains("Transition::Finish.rule()"));
        assert!(file.contains("Role::Moves"));
    }

    #[test]
    fn each_kind_of_command_has_a_template_of_its_own() {
        let fs = fs_with_app();
        add_command(&fs, &add_request("open", Takes::Creates(transition("New")))).unwrap();
        add_command(&fs, &add_request("look", Takes::Reads)).unwrap();
        assert!(
            fs.get("/work/demo/src/application/open.rs")
                .contains("Role::Creates")
        );
        assert!(
            fs.get("/work/demo/src/application/look.rs")
                .contains("Role::Reads")
        );
        assert!(
            fs.get("/work/demo/src/application/look.rs")
                .contains("kit::subjects")
        );
    }

    #[test]
    fn a_command_that_exists_is_not_overwritten_and_changes_nothing() {
        let fs = fs_with_app();
        let before = fs.get("/work/demo/src/application/mod.rs");
        let error = add_command(&fs, &add_request("new", Takes::Reads)).unwrap_err();
        assert!(error.to_string().contains("exists already"));
        assert_eq!(fs.get("/work/demo/src/application/mod.rs"), before);
    }

    #[test]
    fn a_module_without_the_marker_is_refused_and_nothing_is_written() {
        let fs = fs_with_app();
        let module = Path::new("/work/demo/src/application/mod.rs");
        let without = fs
            .get("/work/demo/src/application/mod.rs")
            .replace(MARKER, "");
        fs.replace(module, &without).unwrap();
        let count = fs.names().len();
        let error = add_command(&fs, &add_request("finish", Takes::Reads)).unwrap_err();
        assert!(error.to_string().contains("marker"));
        assert_eq!(fs.names().len(), count);
    }

    #[test]
    fn a_directory_that_is_no_app_is_refused() {
        let fs = MemFs::default();
        let error = add_command(&fs, &add_request("finish", Takes::Reads)).unwrap_err();
        assert!(error.to_string().contains("agentapp new"));
    }

    #[test]
    fn a_command_declared_already_is_refused() {
        let fs = fs_with_app();
        let module = Path::new("/work/demo/src/application/mod.rs");
        let declared = fs
            .get("/work/demo/src/application/mod.rs")
            .replace("mod new;", "mod new;\nmod look;");
        fs.replace(module, &declared).unwrap();
        let error = add_command(&fs, &add_request("look", Takes::Reads)).unwrap_err();
        assert!(error.to_string().contains("declares"));
        assert!(!fs.exists(Path::new("/work/demo/src/application/look.rs")));
    }
}
