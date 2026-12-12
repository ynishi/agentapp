//! Outcome: the result of one run and its exit code.
//!
//! Only domain values live here. The JSON an outcome is printed as is made by
//! the adapter.

use std::collections::BTreeMap;

use crate::domain::actor::ActorKind;
use crate::domain::record::{Scalar, Status};
use crate::domain::verdict::Verdict;

/// What a refused run tells the caller not to do.
const REFUSED_DONT: [&str; 2] = [
    "do not write the ledger directly",
    "do not claim a different actor",
];

/// What went wrong, what it means and what to do about it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ErrorInfo {
    what: String,
    why: String,
    fix: String,
    dont: Vec<String>,
}

impl ErrorInfo {
    pub fn new(
        what: impl Into<String>,
        why: impl Into<String>,
        fix: impl Into<String>,
    ) -> ErrorInfo {
        ErrorInfo {
            what: what.into(),
            why: why.into(),
            fix: fix.into(),
            dont: Vec::new(),
        }
    }

    pub fn with_dont(mut self, dont: &[&str]) -> ErrorInfo {
        self.dont = dont.iter().map(|item| item.to_string()).collect();
        self
    }

    /// An error for a refusal, carrying the default entries in `dont`.
    pub fn refused(
        what: impl Into<String>,
        why: impl Into<String>,
        fix: impl Into<String>,
    ) -> ErrorInfo {
        ErrorInfo::new(what, why, fix).with_dont(&REFUSED_DONT)
    }

    pub fn what(&self) -> &str {
        &self.what
    }

    pub fn why(&self) -> &str {
        &self.why
    }

    pub fn fix(&self) -> &str {
        &self.fix
    }

    pub fn dont(&self) -> &[String] {
        &self.dont
    }
}

/// A value a command's data holds: nothing (a key that is present with no
/// value), a scalar, a list or a named group.
#[derive(Clone, Debug, PartialEq)]
pub enum DataValue {
    Null,
    Scalar(Scalar),
    List(Vec<DataValue>),
    Map(Data),
}

/// A command's own data: named values, one per name, ordered by name (a name
/// given twice keeps its last value). It has no JSON in it; the adapter writes it.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Data {
    pairs: BTreeMap<String, DataValue>,
}

impl Data {
    pub fn of<I, K>(pairs: I) -> Data
    where
        I: IntoIterator<Item = (K, DataValue)>,
        K: Into<String>,
    {
        Data {
            pairs: pairs
                .into_iter()
                .map(|(name, value)| (name.into(), value))
                .collect(),
        }
    }

    pub fn pairs(&self) -> &BTreeMap<String, DataValue> {
        &self.pairs
    }
}

/// A subject's state before and after a transition.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StateChange {
    subject: String,
    from: Option<String>,
    to: String,
}

impl StateChange {
    pub(crate) fn new(
        subject: impl Into<String>,
        from: Option<&str>,
        to: impl Into<String>,
    ) -> StateChange {
        StateChange {
            subject: subject.into(),
            from: from.map(str::to_string),
            to: to.into(),
        }
    }

    pub fn subject(&self) -> &str {
        &self.subject
    }

    pub fn from(&self) -> Option<&str> {
        self.from.as_deref()
    }

    pub fn to(&self) -> &str {
        &self.to
    }
}

/// What an executor returns when the command succeeded. It carries no state
/// change: the run decides that when it applies a transition.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Done {
    text: String,
    data: Data,
}

impl Done {
    pub fn new(text: impl Into<String>, data: Data) -> Done {
        Done {
            text: text.into(),
            data,
        }
    }

    pub fn text(&self) -> &str {
        &self.text
    }

    pub fn data(&self) -> &Data {
        &self.data
    }
}

/// The run succeeded and applied a transition. Built by the app's run only.
#[derive(Clone, Debug, PartialEq)]
pub struct AppliedRun {
    done: Done,
    state: StateChange,
}

impl AppliedRun {
    pub(crate) fn new(done: Done, state: StateChange) -> AppliedRun {
        AppliedRun { done, state }
    }

    pub fn text(&self) -> &str {
        self.done.text()
    }

    pub fn data(&self) -> &Data {
        self.done.data()
    }

    pub fn state(&self) -> &StateChange {
        &self.state
    }
}

/// The machine refused the transition for this actor; the command did not run.
/// Built by the app's run only.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RefusedRun {
    error: ErrorInfo,
}

impl RefusedRun {
    pub(crate) fn new(error: ErrorInfo) -> RefusedRun {
        RefusedRun { error }
    }

    pub fn error(&self) -> &ErrorInfo {
        &self.error
    }
}

/// The command ran and failed. `returncode` is the exit code it asked for;
/// `text` is what it wrote before it failed.
#[derive(Clone, Debug, PartialEq)]
pub struct FailedRun {
    error: ErrorInfo,
    returncode: i32,
    data: Data,
    text: String,
}

impl FailedRun {
    pub fn new(
        error: ErrorInfo,
        returncode: i32,
        data: Data,
        text: impl Into<String>,
    ) -> FailedRun {
        FailedRun {
            error,
            returncode,
            data,
            text: text.into(),
        }
    }

    pub fn error(&self) -> &ErrorInfo {
        &self.error
    }

    pub fn returncode(&self) -> i32 {
        self.returncode
    }

    pub fn data(&self) -> &Data {
        &self.data
    }

    pub fn text(&self) -> &str {
        &self.text
    }
}

/// What a run came to. Only `Applied` holds a state change.
#[derive(Clone, Debug, PartialEq)]
pub enum RunResult {
    /// It succeeded and applied no transition.
    Ok(Done),
    Applied(AppliedRun),
    Refused(RefusedRun),
    Failed(FailedRun),
    /// The command could not be run as it is: resolving, the ledger or the app is wrong.
    Unusable(ErrorInfo),
}

impl RunResult {
    pub fn status(&self) -> Status {
        match self {
            RunResult::Ok(_) | RunResult::Applied(_) => Status::Ok,
            RunResult::Refused(_) => Status::Refused,
            RunResult::Failed(_) => Status::Failed,
            RunResult::Unusable(_) => Status::Unusable,
        }
    }
}

/// A transition reachable from the state after a run, and who may take it.
///
/// `subject` is the subject it would act on. `verdict` says whether the
/// running actor may take it and, if not, why; it is never `StateDiffers`.
/// How a step is spelled as a command is not known here.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct NextStep {
    transition: String,
    subject: Option<String>,
    actors: Vec<ActorKind>,
    effect: String,
    verdict: Verdict,
}

impl NextStep {
    pub(crate) fn new(
        transition: impl Into<String>,
        subject: Option<&str>,
        actors: Vec<ActorKind>,
        effect: impl Into<String>,
        verdict: Verdict,
    ) -> NextStep {
        NextStep {
            transition: transition.into(),
            subject: subject.map(str::to_string),
            actors,
            effect: effect.into(),
            verdict,
        }
    }

    pub fn transition(&self) -> &str {
        &self.transition
    }

    pub fn subject(&self) -> Option<&str> {
        self.subject.as_deref()
    }

    pub fn actors(&self) -> &[ActorKind] {
        &self.actors
    }

    pub fn effect(&self) -> &str {
        &self.effect
    }

    pub fn verdict(&self) -> &Verdict {
        &self.verdict
    }
}

/// One run: what every kind of result has, and the result itself.
///
/// `next` is set when the run has a subject, and `record` when the run was
/// appended to the ledger; either may be missing whatever the result.
#[derive(Clone, Debug, PartialEq)]
pub struct Outcome {
    command: String,
    actor: String,
    result: RunResult,
    next: Vec<NextStep>,
    record: Option<u64>,
}

impl Outcome {
    /// For the app's run only (crate-private): the one place an outcome is made.
    pub(crate) fn new(
        command: impl Into<String>,
        actor: impl Into<String>,
        result: RunResult,
        next: Vec<NextStep>,
        record: Option<u64>,
    ) -> Outcome {
        Outcome {
            command: command.into(),
            actor: actor.into(),
            result,
            next,
            record,
        }
    }

    pub fn command(&self) -> &str {
        &self.command
    }

    pub fn actor(&self) -> &str {
        &self.actor
    }

    pub fn result(&self) -> &RunResult {
        &self.result
    }

    pub fn next(&self) -> &[NextStep] {
        &self.next
    }

    pub fn record(&self) -> Option<u64> {
        self.record
    }
}

/// R8: ok 0, refused 1, failed its own returncode (default 1), unusable 2.
///
/// A failed run never exits 0: a returncode of 0 would read as success, so it
/// becomes 1.
pub fn exit_code(result: &RunResult) -> i32 {
    match result {
        RunResult::Ok(_) | RunResult::Applied(_) => 0,
        RunResult::Refused(_) => 1,
        RunResult::Failed(failed) => match failed.returncode() {
            0 => 1,
            code => code,
        },
        RunResult::Unusable(_) => 2,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn error() -> ErrorInfo {
        ErrorInfo::new("what", "why", "fix")
    }

    #[test]
    fn exit_code_follows_the_status() {
        let ok = RunResult::Ok(Done::default());
        let applied = RunResult::Applied(AppliedRun::new(
            Done::default(),
            StateChange::new("P-1", None, "draft"),
        ));
        let refused = RunResult::Refused(RefusedRun::new(error()));
        let unusable = RunResult::Unusable(error());
        assert_eq!(exit_code(&ok), 0);
        assert_eq!(exit_code(&applied), 0);
        assert_eq!(exit_code(&refused), 1);
        assert_eq!(exit_code(&unusable), 2);
    }

    #[test]
    fn a_failed_run_exits_with_its_own_code_but_never_zero() {
        let failed = |code| RunResult::Failed(FailedRun::new(error(), code, Data::default(), ""));
        assert_eq!(exit_code(&failed(1)), 1);
        assert_eq!(exit_code(&failed(7)), 7);
        assert_eq!(exit_code(&failed(0)), 1);
    }

    #[test]
    fn a_refusal_carries_the_default_dont() {
        let refused = ErrorInfo::refused("what", "why", "fix");
        assert_eq!(refused.dont().len(), 2);
        assert!(error().dont().is_empty());
    }

    #[test]
    fn data_is_ordered_by_name() {
        let data = Data::of([
            ("b", DataValue::Scalar(Scalar::Int(2))),
            ("a", DataValue::Scalar(Scalar::Bool(true))),
        ]);
        let names: Vec<&str> = data.pairs().keys().map(String::as_str).collect();
        assert_eq!(names, ["a", "b"]);
        let twice = Data::of([
            ("a", DataValue::Scalar(Scalar::Int(1))),
            ("a", DataValue::Scalar(Scalar::Int(2))),
        ]);
        assert_eq!(twice.pairs().len(), 1);
    }
}
