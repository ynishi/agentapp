//! The flow file: TOML as it is written, and the one mapper from it to a `FlowDef`.
//!
//! ```toml
//! name = "release"
//! summary = "Release steps: an agent prepares, a person signs off."
//! ids = "R"                                  # subjects are R-1, R-2, ...
//! states = ["drafted", "built", "approved"]
//!
//! [[step]]
//! name = "draft"                             # 'to' and no 'from': makes a subject
//! to = "drafted"
//! by = ["ai", "human"]
//! run = ["sh", "scripts/draft.sh"]           # a program and its words
//!
//! [[step]]
//! name = "approve"                           # no 'run': only recorded
//! from = ["built"]
//! to = "approved"
//! by = ["human"]
//! approver = { other_than = "draft" }        # or { named = "human:alice" }
//!
//! [[step]]
//! name = "lint"                              # no 'to': changes no state
//! run = "scripts/lint.sh"                    # one word: the file is run as it is
//! ```

use std::path::Path;

use anyhow::{Context, Result, bail, ensure};
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::domain::actor::ActorKind;
use crate::flow::models::{ApproverDef, FlowDef, Gate, Program, StepDef, StepKind};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct FlowFile {
    name: String,
    #[serde(default)]
    summary: String,
    ids: String,
    states: Vec<String>,
    #[serde(default, rename = "step")]
    steps: Vec<StepEntry>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct StepEntry {
    name: String,
    #[serde(default)]
    help: String,
    #[serde(default)]
    from: Vec<String>,
    to: Option<String>,
    #[serde(default)]
    by: Vec<String>,
    approver: Option<ApproverEntry>,
    run: Option<RunEntry>,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum RunEntry {
    Word(String),
    Words(Vec<String>),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ApproverEntry {
    named: Option<String>,
    other_than: Option<String>,
}

fn kind_of(text: &str) -> Result<ActorKind> {
    match text {
        "ai" => Ok(ActorKind::Ai),
        "human" => Ok(ActorKind::Human),
        _ => bail!("'by' names \"ai\" or \"human\", got {text:?}"),
    }
}

fn approver_of(entry: Option<ApproverEntry>) -> Result<ApproverDef> {
    match entry {
        None => Ok(ApproverDef::Kind),
        Some(ApproverEntry {
            named: Some(actor),
            other_than: None,
        }) => Ok(ApproverDef::Named(actor)),
        Some(ApproverEntry {
            named: None,
            other_than: Some(step),
        }) => Ok(ApproverDef::OtherThan(step)),
        Some(_) => {
            bail!("'approver' is {{ named = \"<actor>\" }} or {{ other_than = \"<step>\" }}")
        }
    }
}

fn step_of(entry: StepEntry) -> Result<StepDef> {
    let name = entry.name.clone();
    let program = match entry.run {
        None => None,
        Some(RunEntry::Word(word)) => Some(Program::new(vec![word])?),
        Some(RunEntry::Words(words)) => Some(Program::new(words)?),
    };
    let kind = match entry.to {
        None => {
            ensure!(
                entry.from.is_empty() && entry.by.is_empty() && entry.approver.is_none(),
                "a step with no 'to' changes no state, so it takes no 'from', 'by' or 'approver'"
            );
            StepKind::Plain
        }
        Some(to) => {
            let actors = entry
                .by
                .iter()
                .map(|kind| kind_of(kind))
                .collect::<Result<Vec<_>>>()?;
            let gate = Gate::new(actors, approver_of(entry.approver)?)?;
            if entry.from.is_empty() {
                StepKind::Creates { to, gate }
            } else {
                StepKind::Moves {
                    from: entry.from,
                    to,
                    gate,
                }
            }
        }
    };
    StepDef::new(entry.name, entry.help, kind, program).with_context(|| format!("step {name:?}"))
}

/// The flow a text declares.
pub fn parse(text: &str) -> Result<FlowDef> {
    let file: FlowFile =
        toml::from_str(text).context("the flow file is not what a flow file holds")?;
    let steps = file
        .steps
        .into_iter()
        .map(step_of)
        .collect::<Result<Vec<_>>>()?;
    FlowDef::new(file.name, file.summary, file.ids, file.states, steps)
}

/// A flow file that was read: the flow, and a short hash of the file's bytes.
/// The hash is part of the version a run is recorded under, so a ledger shows
/// when the declaration changed.
pub struct Loaded {
    pub def: FlowDef,
    pub digest: String,
}

/// Read the flow file at `path`. A file that is not there and a file that does
/// not declare a flow are different errors.
pub fn read(path: &Path) -> Result<Loaded> {
    let text = match std::fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            bail!(
                "there is no flow file at {}: write one, or run from the directory that has it",
                path.display()
            )
        }
        Err(error) => return Err(error).with_context(|| format!("cannot read {}", path.display())),
    };
    let def = parse(&text).with_context(|| format!("{}", path.display()))?;
    let digest = format!("{:x}", Sha256::digest(text.as_bytes()));
    Ok(Loaded {
        def,
        digest: digest[..12].to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const HEAD: &str = "name = \"release\"\nids = \"R\"\nstates = [\"drafted\", \"built\"]\n";

    fn with(steps: &str) -> Result<FlowDef> {
        parse(&format!("{HEAD}{steps}"))
    }

    #[test]
    fn the_three_kinds_of_step_are_read() {
        let def = with(
            "[[step]]\nname = \"draft\"\nto = \"drafted\"\nby = [\"ai\"]\nrun = [\"sh\", \"d.sh\"]\n\
             [[step]]\nname = \"build\"\nfrom = [\"drafted\"]\nto = \"built\"\nby = [\"human\"]\n\
             approver = { other_than = \"draft\" }\n\
             [[step]]\nname = \"lint\"\nrun = \"scripts/lint.sh\"\n",
        )
        .unwrap();
        let steps = def.steps();
        assert!(matches!(steps[0].kind(), StepKind::Creates { .. }));
        assert_eq!(steps[0].program().unwrap().words(), ["sh", "d.sh"]);
        let StepKind::Moves { gate, .. } = steps[1].kind() else {
            panic!("build moves");
        };
        assert_eq!(
            gate.approver(),
            &ApproverDef::OtherThan("draft".to_string())
        );
        assert!(steps[1].program().is_none());
        assert_eq!(steps[2].kind(), &StepKind::Plain);
        assert_eq!(steps[2].program().unwrap().words(), ["scripts/lint.sh"]);
    }

    #[test]
    fn what_a_flow_file_does_not_hold_is_refused() {
        assert!(parse("name = ").is_err());
        assert!(parse(&format!("{HEAD}colour = \"red\"\n")).is_err());
        assert!(with("[[step]]\nname = \"x\"\nto = \"built\"\nby = [\"robot\"]\n").is_err());
        assert!(with("[[step]]\nname = \"x\"\nto = \"built\"\n").is_err());
        assert!(with("[[step]]\nname = \"x\"\nby = [\"ai\"]\nrun = \"x.sh\"\n").is_err());
        assert!(
            with("[[step]]\nname = \"x\"\nto = \"built\"\nby = [\"ai\"]\napprover = {}\n").is_err()
        );
    }

    #[test]
    fn a_missing_file_says_so() {
        let error = read(Path::new("/nonexistent/flow.toml")).err().unwrap();
        assert!(format!("{error:#}").contains("there is no flow file"));
    }
}
