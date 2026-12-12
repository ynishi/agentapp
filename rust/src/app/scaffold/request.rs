//! The values of a scaffold request: the name of an app, the name of a command,
//! and what the command takes. A name that is not good is refused when the value
//! is made, so nothing is written for it.

use anyhow::{Result, bail};

/// Words a Rust module or a type cannot be named.
const KEYWORDS: &[&str] = &[
    "abstract", "as", "async", "await", "become", "box", "break", "const", "continue", "crate",
    "do", "dyn", "else", "enum", "extern", "false", "final", "fn", "for", "gen", "if", "impl",
    "in", "let", "loop", "macro", "match", "mod", "move", "mut", "override", "priv", "pub", "ref",
    "return", "self", "static", "struct", "super", "trait", "true", "try", "type", "typeof",
    "unsafe", "unsized", "use", "virtual", "where", "while", "yield",
];

/// The crates the generated code names in its paths: a module of the same name
/// would make them ambiguous.
const CRATES: &[&str] = &["agentapp", "alloc", "anyhow", "clap", "core", "std"];

/// `text` as a name: a lowercase identifier (a-z, 0-9 and `_`, starting with a
/// letter, no empty part), that is not a built-in command, a Rust keyword or a
/// crate the generated code uses.
fn check_name(kind: &str, text: &str, builtins: &[&str]) -> Result<()> {
    let mut chars = text.chars();
    let starts_well = chars.next().is_some_and(|c| c.is_ascii_lowercase());
    let rest_well = chars.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_');
    if !starts_well || !rest_well {
        bail!(
            "the {kind} {text:?} is not a lowercase identifier (a-z, 0-9 and _, starting with a letter)"
        );
    }
    if text.ends_with('_') || text.contains("__") {
        bail!("the {kind} {text:?} has an empty part between underscores");
    }
    if builtins.contains(&text) {
        bail!("the {kind} {text:?} is the name of a built-in command");
    }
    if KEYWORDS.contains(&text) {
        bail!("the {kind} {text:?} is a Rust keyword");
    }
    if CRATES.contains(&text) {
        bail!("the {kind} {text:?} is the name of a crate the generated code uses");
    }
    Ok(())
}

/// `text` in upper camel case: `my_app` is `MyApp`.
pub fn camel(text: &str) -> String {
    text.split('_')
        .filter(|part| !part.is_empty())
        .map(|part| {
            let mut chars = part.chars();
            chars
                .next()
                .map(|first| first.to_ascii_uppercase().to_string() + chars.as_str())
                .unwrap_or_default()
        })
        .collect()
}

/// The name of an app (and of its crate and its program).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AppName(String);

impl AppName {
    /// `builtins` are the names of the built-in commands of the framework.
    pub fn parse(text: &str, builtins: &[&str]) -> Result<AppName> {
        check_name("app name", text, builtins)?;
        Ok(AppName(text.to_string()))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }
}

/// The name of a command (and of its file and its module).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CommandName(String);

impl CommandName {
    /// `builtins` are the names of the built-in commands of the framework.
    pub fn parse(text: &str, builtins: &[&str]) -> Result<CommandName> {
        check_name("command name", text, builtins)?;
        Ok(CommandName(text.to_string()))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }
}

/// The name of a transition as its variant in the machine is named, such as
/// `Finish`: upper camel case, letters and digits. Made by `parse` only.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TransitionName(String);

impl TransitionName {
    pub fn parse(name: &str) -> Result<TransitionName> {
        let mut chars = name.chars();
        let starts_well = chars.next().is_some_and(|c| c.is_ascii_uppercase());
        if !starts_well || !chars.all(|c| c.is_ascii_alphanumeric()) {
            bail!(
                "the transition {name:?} is not a variant name (upper camel case, such as Finish)"
            );
        }
        Ok(TransitionName(name.to_string()))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }
}

/// What a new command takes: a creating transition, a moving transition, or
/// none, only reading.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Takes {
    Creates(TransitionName),
    Moves(TransitionName),
    Reads,
}

impl Takes {
    /// The variant name of the transition, if it takes one.
    pub fn transition(&self) -> Option<&str> {
        match self {
            Takes::Creates(name) | Takes::Moves(name) => Some(name.as_str()),
            Takes::Reads => None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const BUILTINS: &[&str] = &["audit", "status"];

    #[test]
    fn a_lowercase_identifier_is_a_name() {
        assert_eq!(
            AppName::parse("my_app2", BUILTINS).unwrap().as_str(),
            "my_app2"
        );
        assert_eq!(
            CommandName::parse("finish", BUILTINS).unwrap().as_str(),
            "finish"
        );
    }

    #[test]
    fn a_name_that_is_not_a_lowercase_identifier_is_refused() {
        for bad in [
            "", "Plan", "2plan", "my-app", "a b", "a_", "a__b", "_a", "plän",
        ] {
            assert!(AppName::parse(bad, BUILTINS).is_err(), "{bad:?}");
            assert!(CommandName::parse(bad, BUILTINS).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn a_builtin_a_keyword_and_a_crate_are_not_names() {
        for bad in [
            "audit", "status", "move", "mod", "agentapp", "anyhow", "clap", "std",
        ] {
            assert!(AppName::parse(bad, BUILTINS).is_err(), "{bad:?}");
            assert!(CommandName::parse(bad, BUILTINS).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn camel_case_joins_the_parts() {
        assert_eq!(camel("finish"), "Finish");
        assert_eq!(camel("my_app2"), "MyApp2");
    }

    #[test]
    fn a_transition_is_named_as_a_variant() {
        assert_eq!(TransitionName::parse("Finish").unwrap().as_str(), "Finish");
        assert!(TransitionName::parse("NewOne2").is_ok());
        for bad in ["", "finish", "Fin-ish", "Fin ish", "Fin::ish"] {
            assert!(TransitionName::parse(bad).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn only_a_command_that_takes_a_transition_has_one() {
        let new = TransitionName::parse("New").unwrap();
        assert_eq!(Takes::Creates(new).transition(), Some("New"));
        assert_eq!(Takes::Reads.transition(), None);
    }
}
