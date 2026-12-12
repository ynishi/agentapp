//! The text the scaffold writes: the template files under `rust/templates`, and
//! the one filling of them. Only `{{app}}`, `{{App}}`, `{{command}}`,
//! `{{Command}}` and `{{transition}}` are replaced, each by a name that was
//! checked, so a value never holds a placeholder of its own.

use std::path::Path;

use super::request::camel;

/// The versions of the crates the generated app depends on besides the
/// framework: the ones the framework itself uses (a test keeps them equal).
pub const ANYHOW_VERSION: &str = "1.0.105";
pub const CLAP_VERSION: &str = "4.6.10";

const CARGO_TOML: &str = include_str!("../../../templates/new/Cargo.toml.tmpl");

/// The files of a new app under `src`, with their templates. The creating
/// command `application/new.rs` is made from the `creates` template.
pub const NEW_FILES: [(&str, &str); 7] = [
    (
        "src/main.rs",
        include_str!("../../../templates/new/main.rs.tmpl"),
    ),
    (
        "src/config.rs",
        include_str!("../../../templates/new/config.rs.tmpl"),
    ),
    (
        "src/models/mod.rs",
        include_str!("../../../templates/new/models_mod.rs.tmpl"),
    ),
    (
        "src/models/machine.rs",
        include_str!("../../../templates/new/machine.rs.tmpl"),
    ),
    (
        "src/application/mod.rs",
        include_str!("../../../templates/new/application_mod.rs.tmpl"),
    ),
    (
        "src/port.rs",
        include_str!("../../../templates/new/port.rs.tmpl"),
    ),
    (
        "src/adapter/mod.rs",
        include_str!("../../../templates/new/adapter_mod.rs.tmpl"),
    ),
];

pub const CREATES: &str = include_str!("../../../templates/add/creates.rs.tmpl");
pub const MOVES: &str = include_str!("../../../templates/add/moves.rs.tmpl");
pub const READS: &str = include_str!("../../../templates/add/reads.rs.tmpl");

/// What the placeholders are replaced by. `app` is empty where the app is not
/// known (`add` does not know it, and its templates do not use it). Only the
/// scaffold makes one, from names it parsed (`AppName`, `CommandName`,
/// `TransitionName`), so no unchecked text reaches a template.
pub(super) struct Values<'a> {
    pub(super) app: &'a str,
    pub(super) command: &'a str,
    pub(super) transition: &'a str,
}

/// `template` with its placeholders replaced.
pub(super) fn fill(template: &str, values: &Values) -> String {
    template
        .replace("{{app}}", values.app)
        .replace("{{App}}", &camel(values.app))
        .replace("{{command}}", values.command)
        .replace("{{Command}}", &camel(values.command))
        .replace("{{transition}}", values.transition)
}

/// The `Cargo.toml` of a new app: its template, then the dependencies, the
/// framework by `framework`, the path of the framework's crate.
pub(super) fn cargo_toml(app: &str, framework: &Path) -> String {
    let values = Values {
        app,
        command: "",
        transition: "",
    };
    let path = framework
        .display()
        .to_string()
        .replace('\\', "\\\\")
        .replace('"', "\\\"");
    format!(
        "{}[dependencies]\n\
         agentapp = {{ path = \"{path}\" }}\n\
         anyhow = \"{ANYHOW_VERSION}\"\n\
         clap = {{ version = \"{CLAP_VERSION}\", default-features = false, features = [\"std\", \"help\", \"usage\", \"error-context\", \"string\"] }}\n",
        fill(CARGO_TOML, &values),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn values() -> Values<'static> {
        Values {
            app: "my_app",
            command: "finish",
            transition: "Finish",
        }
    }

    #[test]
    fn the_five_placeholders_are_replaced() {
        let text = fill(
            "{{app}} {{App}} {{command}} {{Command}} {{transition}}",
            &values(),
        );
        assert_eq!(text, "my_app MyApp finish Finish Finish");
    }

    #[test]
    fn nothing_else_is_replaced() {
        assert_eq!(fill("{{other}} {app}", &values()), "{{other}} {app}");
    }

    #[test]
    fn every_template_is_left_with_no_placeholder() {
        let all = NEW_FILES
            .iter()
            .map(|(_, template)| *template)
            .chain([CREATES, MOVES, READS, CARGO_TOML]);
        for template in all {
            let text = fill(template, &values());
            assert!(!text.contains("{{"), "{text}");
        }
    }

    #[test]
    fn the_add_templates_do_not_need_the_app() {
        for template in [CREATES, MOVES, READS] {
            assert!(!template.contains("{{app}}") && !template.contains("{{App}}"));
        }
    }

    #[test]
    fn every_file_starts_with_a_contract_comment() {
        let all = NEW_FILES
            .iter()
            .map(|(_, template)| *template)
            .chain([CREATES, MOVES, READS]);
        for template in all {
            assert!(template.starts_with("//!"), "{template}");
        }
        assert!(CARGO_TOML.starts_with('#'));
    }

    #[test]
    fn the_manifest_names_the_app_the_framework_and_an_empty_workspace() {
        let text = cargo_toml("demo", Path::new("/the/framework"));
        assert!(text.contains("name = \"demo\""));
        assert!(text.contains("edition = \"2024\""));
        assert!(text.contains("publish = false"));
        assert!(text.contains("\n[workspace]\n"));
        assert!(text.contains("agentapp = { path = \"/the/framework\" }"));
        assert!(text.contains(&format!("anyhow = \"{ANYHOW_VERSION}\"")));
        assert!(text.contains(&format!("version = \"{CLAP_VERSION}\"")));
    }

    #[test]
    fn the_versions_are_the_ones_of_the_framework() {
        let manifest = include_str!("../../../Cargo.toml");
        assert!(manifest.contains(&format!("anyhow = \"{ANYHOW_VERSION}\"")));
        assert!(manifest.contains(&format!("clap = {{ version = \"{CLAP_VERSION}\"")));
    }
}
