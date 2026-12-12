//! The declaration of a flow: its states, its steps and the program each step
//! starts. These are values and their rules only; nothing here reads a file or
//! starts a process.
//!
//! What a step may name of the machine (a declared state, an approver that
//! reads as an actor, a transition that exists) is the machine's to check, in
//! `Machine::new`; the declaration checks what is its own.

use anyhow::{Result, bail, ensure};

use crate::domain::actor::ActorKind;

/// A name of a flow or of a step: `[a-z0-9][a-z0-9_-]*`. The name of a flow is
/// the name of its state directory, so nothing that reads as a path is one.
fn is_name(text: &str) -> bool {
    let mut chars = text.chars();
    let first = chars
        .next()
        .is_some_and(|c| c.is_ascii_lowercase() || c.is_ascii_digit());
    first && chars.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-')
}

/// The prefix of a subject's id: a letter, then letters and digits.
fn is_prefix(text: &str) -> bool {
    let mut chars = text.chars();
    chars.next().is_some_and(|c| c.is_ascii_alphabetic())
        && chars.all(|c| c.is_ascii_alphanumeric())
}

/// What a step starts: a program and the words it is always given. It has at
/// least one word, and the first one is not empty.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Program {
    words: Vec<String>,
}

impl Program {
    pub fn new(words: Vec<String>) -> Result<Program> {
        match words.first() {
            None => bail!("a program has at least one word"),
            Some(first) if first.trim().is_empty() => {
                bail!("the first word of a program is not empty")
            }
            // One text is one word: a line with spaces would be read as the
            // name of a file and fail only when the step is taken.
            Some(first) if first.contains(char::is_whitespace) => {
                bail!(
                    "{first:?} is one word; write a program and its words as a list, such as [\"sh\", \"scripts/x.sh\"]"
                )
            }
            Some(_) => Ok(Program { words }),
        }
    }

    pub fn words(&self) -> &[String] {
        &self.words
    }
}

/// Who approves a step, beyond the kind of actor it allows.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ApproverDef {
    /// Any actor of an allowed kind.
    Kind,
    /// Only this actor, written as `human:alice`.
    Named(String),
    /// Any allowed actor but the one who last took the named step on the subject.
    OtherThan(String),
}

/// Who may take a step that changes a state: at least one kind of actor.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Gate {
    actors: Vec<ActorKind>,
    approver: ApproverDef,
}

impl Gate {
    pub fn new(actors: Vec<ActorKind>, approver: ApproverDef) -> Result<Gate> {
        ensure!(
            !actors.is_empty(),
            "a step that changes a state says who may take it"
        );
        for (index, kind) in actors.iter().enumerate() {
            ensure!(
                !actors[..index].contains(kind),
                "a step names each kind of actor once; named twice: {:?}",
                kind.as_str()
            );
        }
        Ok(Gate { actors, approver })
    }

    pub fn actors(&self) -> &[ActorKind] {
        &self.actors
    }

    pub fn approver(&self) -> &ApproverDef {
        &self.approver
    }
}

/// What a step does to a subject. Only a step that changes a state has a gate.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum StepKind {
    /// It changes no state: its program is run and the run is recorded.
    Plain,
    /// It makes a new subject, in the state `to`.
    Creates { to: String, gate: Gate },
    /// It moves a subject that is in one of `from` to `to`.
    Moves {
        from: Vec<String>,
        to: String,
        gate: Gate,
    },
}

/// One step of a flow. A step with no program only records that it was taken.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StepDef {
    name: String,
    help: String,
    kind: StepKind,
    program: Option<Program>,
}

impl StepDef {
    /// Refuses a name that is not one, a step that would do nothing (no state
    /// to change and no program), and a moving step with no state to move from.
    pub fn new(
        name: impl Into<String>,
        help: impl Into<String>,
        kind: StepKind,
        program: Option<Program>,
    ) -> Result<StepDef> {
        let name = name.into();
        ensure!(
            is_name(&name),
            "the name of a step is lower-case letters, digits, '_' and '-', got {name:?}"
        );
        match &kind {
            StepKind::Plain => ensure!(
                program.is_some(),
                "the step {name:?} changes no state and runs nothing: give it 'to' or 'run'"
            ),
            StepKind::Moves { from, .. } => ensure!(
                !from.is_empty(),
                "the step {name:?} moves a subject, so it names the states it moves from"
            ),
            StepKind::Creates { .. } => {}
        }
        Ok(StepDef {
            name,
            help: help.into(),
            kind,
            program,
        })
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    pub fn help(&self) -> &str {
        &self.help
    }

    pub fn kind(&self) -> &StepKind {
        &self.kind
    }

    pub fn program(&self) -> Option<&Program> {
        self.program.as_ref()
    }
}

/// A checked flow. Built only by `FlowDef::new`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FlowDef {
    name: String,
    summary: String,
    prefix: String,
    states: Vec<String>,
    steps: Vec<StepDef>,
}

impl FlowDef {
    /// Refuses a name that is not one, an empty id prefix, a step named twice,
    /// and steps that move a subject when no step makes one.
    pub fn new(
        name: impl Into<String>,
        summary: impl Into<String>,
        prefix: impl Into<String>,
        states: Vec<String>,
        steps: Vec<StepDef>,
    ) -> Result<FlowDef> {
        let name = name.into();
        let prefix = prefix.into();
        ensure!(
            is_name(&name),
            "the name of a flow is lower-case letters, digits, '_' and '-', got {name:?}"
        );
        ensure!(
            is_prefix(&prefix),
            "'ids' is the prefix of a subject's id: a letter, then letters and digits, such as \"R\"; got {prefix:?}"
        );
        for state in &states {
            ensure!(
                is_name(state),
                "the name of a state is lower-case letters, digits, '_' and '-', got {state:?}"
            );
        }
        for (index, step) in steps.iter().enumerate() {
            ensure!(
                !steps[..index].iter().any(|other| other.name == step.name),
                "a flow names each step once; named twice: {:?}",
                step.name
            );
        }
        let moves = steps
            .iter()
            .any(|step| matches!(step.kind, StepKind::Moves { .. }));
        let creates = steps
            .iter()
            .any(|step| matches!(step.kind, StepKind::Creates { .. }));
        ensure!(
            creates || !moves,
            "a flow whose steps move a subject has a step that makes one (a step with 'to' and no 'from')"
        );
        Ok(FlowDef {
            name,
            summary: summary.into(),
            prefix,
            states,
            steps,
        })
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    pub fn summary(&self) -> &str {
        &self.summary
    }

    pub fn prefix(&self) -> &str {
        &self.prefix
    }

    pub fn states(&self) -> &[String] {
        &self.states
    }

    pub fn steps(&self) -> &[StepDef] {
        &self.steps
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn program() -> Program {
        Program::new(vec!["sh".to_string(), "x.sh".to_string()]).unwrap()
    }

    fn gate() -> Gate {
        Gate::new(vec![ActorKind::Ai, ActorKind::Human], ApproverDef::Kind).unwrap()
    }

    fn creates() -> StepDef {
        let kind = StepKind::Creates {
            to: "open".to_string(),
            gate: gate(),
        };
        StepDef::new("open", "", kind, None).unwrap()
    }

    fn moves(name: &str) -> StepDef {
        let kind = StepKind::Moves {
            from: vec!["open".to_string()],
            to: "closed".to_string(),
            gate: gate(),
        };
        StepDef::new(name, "", kind, Some(program())).unwrap()
    }

    #[test]
    fn a_program_has_a_first_word() {
        assert!(Program::new(Vec::new()).is_err());
        assert!(Program::new(vec![" ".to_string()]).is_err());
        assert!(Program::new(vec!["sh scripts/x.sh".to_string()]).is_err());
        assert_eq!(program().words().len(), 2);
    }

    #[test]
    fn a_gate_names_at_least_one_kind_and_each_once() {
        assert!(Gate::new(Vec::new(), ApproverDef::Kind).is_err());
        assert!(Gate::new(vec![ActorKind::Ai, ActorKind::Ai], ApproverDef::Kind).is_err());
    }

    #[test]
    fn a_name_that_reads_as_a_path_is_refused() {
        for name in ["", "../x", "a/b", "Build", ".hidden", "-x"] {
            assert!(
                StepDef::new(name, "", StepKind::Plain, Some(program())).is_err(),
                "{name:?}"
            );
            assert!(
                FlowDef::new(name, "", "R", Vec::new(), Vec::new()).is_err(),
                "{name:?}"
            );
        }
    }

    #[test]
    fn a_step_that_would_do_nothing_is_refused() {
        assert!(StepDef::new("lint", "", StepKind::Plain, None).is_err());
        let nowhere = StepKind::Moves {
            from: Vec::new(),
            to: "closed".to_string(),
            gate: gate(),
        };
        assert!(StepDef::new("close", "", nowhere, None).is_err());
    }

    #[test]
    fn a_flow_names_each_step_once_and_makes_what_it_moves() {
        let states = || vec!["open".to_string(), "closed".to_string()];
        assert!(FlowDef::new("f", "", "R", states(), vec![creates(), moves("close")]).is_ok());
        assert!(
            FlowDef::new(
                "f",
                "",
                "R",
                states(),
                vec![creates(), moves("close"), moves("close")]
            )
            .is_err()
        );
        assert!(FlowDef::new("f", "", "R", states(), vec![moves("close")]).is_err());
        for prefix in [" ", " R", "R-", "1R"] {
            assert!(
                FlowDef::new("f", "", prefix, states(), vec![creates()]).is_err(),
                "{prefix:?}"
            );
        }
        assert!(FlowDef::new("f", "", "R", vec![" ".to_string()], Vec::new()).is_err());
    }
}
