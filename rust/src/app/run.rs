//! The single execution path: every run of every command goes through `run`.
//!
//! `run` owns R5 (one exclusive transaction from reading to appending), R6
//! (one call record per run, whatever the status), R7 (an app-changed record
//! when the app's version differs from the last record's), R14 (a missing,
//! broken or unreadable ledger makes the run unusable and nothing executes,
//! except for a run that reads the ledger raw, `Body::Raw`) and R10 (next
//! steps from the state after the run).
//!
//! The caller resolves the command and its arguments into a `Call`: an error
//! found before the lock was taken, a command with no transition, or a command
//! with a transition already found in the machine and the kind of change it
//! makes. Running the command and saying what it did (`Exec`) is the
//! executor's job; refusing it, changing a subject's state and building the
//! `Outcome` are `run`'s.
//!
//! Not recorded, because there is nothing to write them to or about: a run
//! whose ledger is missing or broken, and a run whose actor setting is
//! malformed.

use std::cell::Cell;

use crate::app::chain::{self, Verification};
use crate::app::ports::{ACTOR_VAR, LedgerError, LedgerHandle, Ports};
use crate::domain::actor::Actor;
use crate::domain::fold::{fold, next_id, project, taken};
use crate::domain::machine::{AtSubject, Machine, Rule, judge, next_steps};
use crate::domain::outcome::{
    AppliedRun, Data, DataValue, Done, ErrorInfo, FailedRun, NextStep, Outcome, RefusedRun,
    RunResult, StateChange,
};
use crate::domain::record::{Effect, Entry, Fields, Invocation, Record, Scalar, TransitionRef};
use crate::domain::verdict::{Handover, Verdict};

/// What an executor says its command did. A refusal and a state change are
/// `run`'s to make, and so are the command, actor, next steps and record of
/// the `Outcome`.
#[derive(Clone, Debug, PartialEq)]
pub enum Exec {
    Done(Done),
    Failed(FailedRun),
    Unusable(ErrorInfo),
}

/// What an executor gets: the actor, the subject the run acts on (only for a
/// command tied to a transition) and the ledger so far.
pub type Executor<'a> = Box<dyn Fn(&Actor, Option<&AtSubject>, &[Record]) -> Exec + 'a>;

/// Box a closure as an `Executor`.
pub fn executor<'a, F>(work: F) -> Executor<'a>
where
    F: Fn(&Actor, Option<&AtSubject>, &[Record]) -> Exec + 'a,
{
    Box::new(work)
}

const INVALID_ACTOR: &str = "invalid";

/// How a run without a transition uses the ledger.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LedgerUse {
    /// R14 applies: a missing or broken ledger makes the run unusable.
    Sound,
    /// The ledger's directory is created before the lock is taken, so the
    /// command (`init`) can run where the ledger does not exist yet.
    Create,
}

/// What a raw executor gets: the actor, the ledger so far, and whether its
/// chain holds. `run` is the one place that judges the chain (`chain::verify`);
/// the executor reads the answer and judges nothing.
pub type RawExecutor<'a> = Box<dyn Fn(&Actor, &[Record], &Verification) -> Exec + 'a>;

/// Box a closure as a `RawExecutor`.
pub fn raw_executor<'a, F>(work: F) -> RawExecutor<'a>
where
    F: Fn(&Actor, &[Record], &Verification) -> Exec + 'a,
{
    Box::new(work)
}

/// The kind of change a command with a transition makes. Each holds the
/// transition already found in the machine and `fields`: the values the
/// transition decided, taken from the parsed input. They go into its record.
pub enum Change {
    /// A creating transition whose new subject's id `run` decides: the next id of `prefix`.
    Creates {
        transition: &'static Rule,
        prefix: String,
        fields: Fields,
    },
    /// A transition of a subject that already exists.
    Moves {
        transition: &'static Rule,
        subject: String,
        fields: Fields,
    },
}

impl Change {
    fn transition(&self) -> &'static Rule {
        match self {
            Change::Creates { transition, .. } | Change::Moves { transition, .. } => transition,
        }
    }

    fn fields(&self) -> &Fields {
        match self {
            Change::Creates { fields, .. } | Change::Moves { fields, .. } => fields,
        }
    }
}

pub enum Body<'a> {
    /// Resolving failed: nothing runs, and the run is unusable with the error.
    Unresolved(ErrorInfo),
    /// A command with no transition: it runs, and no subject's state changes.
    Plain {
        execute: Executor<'a>,
        ledger: LedgerUse,
    },
    /// A command tied to a transition. It always runs on a sound ledger.
    Changing {
        execute: Executor<'a>,
        change: Change,
    },
    /// A command with no transition that reads the ledger raw (`audit verify`).
    /// R14 does not stop the run: the executor is given the records even when
    /// their chain does not hold, and the verification of the chain. A ledger
    /// that cannot be parsed never reaches the executor: the run is failed, with
    /// the line number. Either way nothing is appended to a broken ledger,
    /// because a record would be glued onto a bad line or extend a bad chain, so
    /// such a run has no record number. A sound ledger is recorded as usual.
    Raw { execute: RawExecutor<'a> },
}

/// One resolved run: the command, its arguments as recorded, and what to do.
pub struct Call<'a> {
    pub command: String,
    pub args: Vec<String>,
    pub body: Body<'a>,
}

/// What `run` decided about one call. A run that applied a transition holds
/// the one reference its result's state change, its record and its next steps
/// are made from; any other run holds the subject it acted on, if it acted on one.
enum Decision {
    Applied {
        result: RunResult,
        reference: TransitionRef,
    },
    Stayed {
        result: RunResult,
        at: Option<AtSubject>,
    },
}

fn unusable(command: &str, actor: &str, error: ErrorInfo) -> Outcome {
    Outcome::new(command, actor, RunResult::Unusable(error), Vec::new(), None)
}

thread_local! {
    /// Whether a run is in progress on this thread. The ledger lock is held for
    /// the whole run, so a run started from inside one would wait for itself.
    static RUNNING: Cell<bool> = const { Cell::new(false) };
}

/// Marks a run as in progress until it is dropped.
struct Running;

impl Running {
    fn enter() -> Option<Running> {
        if RUNNING.replace(true) {
            None
        } else {
            Some(Running)
        }
    }
}

impl Drop for Running {
    fn drop(&mut self) {
        RUNNING.set(false);
    }
}

/// Run one call and return its Outcome.
pub fn run(call: &Call, machine: &Machine, ports: &Ports) -> Outcome {
    let Some(_running) = Running::enter() else {
        return unusable(
            &call.command,
            INVALID_ACTOR,
            ErrorInfo::new(
                "a command started another run while it was running",
                "the ledger lock is held for the whole run, so a nested run would wait for itself",
                "do the work in one command, or call the other command from outside any command",
            ),
        );
    };
    guarded(call, machine, ports)
}

fn guarded(call: &Call, machine: &Machine, ports: &Ports) -> Outcome {
    let actor = match ports.actors.actor() {
        Ok(actor) => actor,
        Err(error) => {
            return unusable(
                &call.command,
                INVALID_ACTOR,
                ErrorInfo::new(
                    "the actor setting is malformed",
                    error.to_string(),
                    format!("set {ACTOR_VAR} to 'human:<name>' or 'ai:<name>', or unset it"),
                ),
            );
        }
    };
    let actor_text = actor.to_string();
    if matches!(
        call.body,
        Body::Plain {
            ledger: LedgerUse::Create,
            ..
        }
    ) {
        if let Err(error) = ports.ledger.create() {
            return from_ledger_error(&call.command, &actor_text, error);
        }
    }
    let mut work = |handle: &mut dyn LedgerHandle| locked(call, machine, ports, &actor, handle);
    match ports.ledger.transact(&mut work) {
        Ok(outcome) => outcome,
        Err(error) => from_ledger_error(&call.command, &actor_text, error),
    }
}

fn from_ledger_error(command: &str, actor: &str, error: LedgerError) -> Outcome {
    let info = match error {
        LedgerError::Missing => ErrorInfo::new(
            "the ledger does not exist",
            "the state directory or its ledger file is missing",
            "run the init command in the project root",
        ),
        broken @ LedgerError::Broken { .. } => broken_info(broken.to_string()),
        LedgerError::Io(detail) => ErrorInfo::new(
            "the ledger cannot be opened or written",
            detail,
            "check that the state directory is writable and the disk has room, then run again",
        ),
    };
    unusable(command, actor, info)
}

fn broken_info(detail: String) -> ErrorInfo {
    ErrorInfo::new(
        "the ledger is broken or unreadable",
        detail,
        "run the audit verify command and repair the ledger before anything else",
    )
    .with_dont(&["do not delete or edit the ledger to get past this"])
}

fn locked(
    call: &Call,
    machine: &Machine,
    ports: &Ports,
    actor: &Actor,
    handle: &mut dyn LedgerHandle,
) -> Result<Outcome, LedgerError> {
    let reads_raw = matches!(call.body, Body::Raw { .. });
    let records = match handle.records() {
        Ok(records) => records,
        Err(LedgerError::Broken { line, reason }) if reads_raw => {
            return Ok(unreadable(&call.command, &actor.to_string(), line, &reason));
        }
        Err(error) => return Err(error),
    };
    // The one place the chain is judged; a raw executor is handed the answer.
    let verification = chain::verify(&records, ports.codec);
    if let (Verification::BrokenAt { seq }, false) = (verification, reads_raw) {
        return Ok(unusable(
            &call.command,
            &actor.to_string(),
            broken_info(format!("record {seq} does not match its hash chain")),
        ));
    }
    let decision = decide(call, actor, &records, &verification);
    if verification != Verification::Sound {
        // A broken ledger is read, never appended to: no record, no next steps.
        let (Decision::Applied { result, .. } | Decision::Stayed { result, .. }) = decision;
        return Ok(Outcome::new(
            call.command.as_str(),
            actor.to_string(),
            result,
            Vec::new(),
            None,
        ));
    }
    let (seq, written) = append(handle, &records, call, actor, ports, &decision)?;
    let next = next_of(&decision, machine, actor, &written);
    let (Decision::Applied { result, .. } | Decision::Stayed { result, .. }) = decision;
    Ok(Outcome::new(
        call.command.as_str(),
        actor.to_string(),
        result,
        next,
        Some(seq),
    ))
}

/// A raw run on a ledger with a line that is not a record: failed, with the
/// number of the line, and nothing appended.
fn unreadable(command: &str, actor: &str, line: usize, reason: &str) -> Outcome {
    let error = ErrorInfo::new(
        format!("the ledger cannot be read: line {line} is not a record"),
        reason,
        "repair the ledger before anything else",
    )
    .with_dont(&["do not delete or edit the ledger to get past this"]);
    let data = Data::of([
        (
            "broken_line",
            DataValue::Scalar(Scalar::Int(i64::try_from(line).unwrap_or(i64::MAX))),
        ),
        ("ok", DataValue::Scalar(Scalar::Bool(false))),
    ]);
    let failed = RunResult::Failed(FailedRun::new(error, 1, data, ""));
    Outcome::new(command, actor, failed, Vec::new(), None)
}

/// R10: the steps after the run, for the subject it applied a transition to or named.
///
/// `written` is the ledger as this run left it, its own record included, so the
/// history is read by `fold::taken` exactly as the next run will read it.
fn next_of(
    decision: &Decision,
    machine: &Machine,
    actor: &Actor,
    written: &[Record],
) -> Vec<NextStep> {
    match decision {
        Decision::Applied { reference, .. } => next_steps(
            machine,
            Some(reference.to_state()),
            actor,
            Some(reference.subject()),
            &taken(written, reference.subject()),
        ),
        Decision::Stayed { at: Some(at), .. } => next_steps(
            machine,
            at.state(),
            actor,
            Some(at.subject()),
            &taken(written, at.subject()),
        ),
        Decision::Stayed { at: None, .. } => Vec::new(),
    }
}

fn stayed(result: RunResult, at: Option<AtSubject>) -> Decision {
    Decision::Stayed { result, at }
}

/// What a command with no transition did, as the run's decision.
fn without_transition(executed: Exec) -> Decision {
    match executed {
        Exec::Done(done) => stayed(RunResult::Ok(done), None),
        Exec::Failed(failed) => stayed(RunResult::Failed(failed), None),
        Exec::Unusable(error) => stayed(RunResult::Unusable(error), None),
    }
}

fn decide(call: &Call, actor: &Actor, records: &[Record], verification: &Verification) -> Decision {
    match &call.body {
        Body::Unresolved(problem) => stayed(RunResult::Unusable(problem.clone()), None),
        Body::Plain { execute, .. } => without_transition(execute(actor, None, records)),
        Body::Raw { execute } => without_transition(execute(actor, records, verification)),
        Body::Changing { execute, change } => {
            decide_change(&call.command, execute, change, actor, records)
        }
    }
}

/// The subject the run acts on, with its state: the one place it is decided.
///
/// A creating run gets the next id of its prefix here, in the lock and before
/// the command runs, so the command reads it and never hands one back. The
/// state is read from the ledger either way, and judging it is `decide_change`'s.
fn target(change: &Change, records: &[Record]) -> AtSubject {
    let subject = match change {
        Change::Creates { prefix, .. } => next_id(&project(records), prefix),
        Change::Moves { subject, .. } => subject.clone(),
    };
    let state = fold(records, &subject);
    AtSubject::new(subject.clone(), state)
}

/// The subject a refused or failed run reports, and so offers next steps for.
///
/// A subject that `run` numbered for a creating run was not named by the
/// caller, and nothing was created, so no next steps are offered for it.
fn reported(change: &Change, target: &AtSubject) -> Option<AtSubject> {
    match change {
        Change::Creates { .. } => None,
        Change::Moves { .. } => Some(target.clone()),
    }
}

/// The step before the command runs, and the run: the one place the machine's
/// verdict on a call is read.
fn decide_change(
    command: &str,
    execute: &Executor,
    change: &Change,
    actor: &Actor,
    records: &[Record],
) -> Decision {
    let target = target(change, records);
    let history = taken(records, target.subject());
    let verdict = judge(change.transition(), target.state(), actor, &history);
    if let Some(error) = refusal(command, &verdict) {
        return stayed(
            RunResult::Refused(RefusedRun::new(error)),
            reported(change, &target),
        );
    }
    match execute(actor, Some(&target), records) {
        Exec::Done(done) => apply(change, &target, done),
        Exec::Failed(failed) => stayed(RunResult::Failed(failed), reported(change, &target)),
        Exec::Unusable(error) => stayed(RunResult::Unusable(error), reported(change, &target)),
    }
}

/// The error of a verdict that refuses: the one place a refusal's words are made.
/// `None` for a verdict that allows.
fn refusal(name: &str, verdict: &Verdict) -> Option<ErrorInfo> {
    let fix = "take one of the allowed steps in next";
    let (why, fix) = match verdict {
        Verdict::Allowed => return None,
        Verdict::StateDiffers(message) => (message, fix.to_string()),
        Verdict::NeedsHuman(message) => (
            message,
            format!("a human must take this step; {fix} instead"),
        ),
        Verdict::NotForActor(message) => (
            message,
            format!("this step is for another kind of actor; {fix}"),
        ),
        Verdict::NeedsActor {
            why,
            who: Handover::Named(named),
        } => (why, format!("hand this step to {named}; {fix} instead")),
        Verdict::NeedsActor {
            why,
            who: Handover::OtherThan(actor),
        } => (
            why,
            format!("another actor than {actor} must take this step; {fix} instead"),
        ),
    };
    Some(ErrorInfo::refused(
        format!("'{name}' is refused"),
        why.as_str(),
        fix,
    ))
}

/// A successful run with a transition: write the transition at the target.
///
/// `decide_change` has already judged it, and the command's data is its own:
/// it is not read here. This is the one place an applied result is made, and
/// its state change comes from the one reference it is recorded with.
fn apply(change: &Change, target: &AtSubject, done: Done) -> Decision {
    let rule = change.transition();
    let reference = TransitionRef::new(
        target.subject(),
        rule.name(),
        target.state(),
        rule.to_state(),
        change.fields().clone(),
    );
    let moved = StateChange::new(
        reference.subject(),
        reference.from_state(),
        reference.to_state(),
    );
    Decision::Applied {
        result: RunResult::Applied(AppliedRun::new(done, moved)),
        reference,
    }
}

/// What the call record says the run did to the subjects.
fn effect_of(decision: &Decision) -> Effect {
    match decision {
        Decision::Applied { reference, .. } => Effect::Applied(reference.clone()),
        Decision::Stayed { result, .. } => Effect::Unapplied(result.status()),
    }
}

/// The app-changed record when the version moved, then the call record. Gives
/// the call record's number.
fn append(
    handle: &mut dyn LedgerHandle,
    records: &[Record],
    call: &Call,
    actor: &Actor,
    ports: &Ports,
    decision: &Decision,
) -> Result<(u64, Vec<Record>), LedgerError> {
    let now = ports.clock.now();
    let version = ports.version.app_version();
    let mut chain: Vec<Record> = records.to_vec();
    let previous = chain.last().map(|last| last.app_version().to_string());
    if let Some(previous) = previous {
        if previous != version {
            let changed = Entry::AppChanged {
                actor: actor.to_string(),
                time: now.clone(),
                app_version: version.clone(),
                previous_version: previous,
            };
            add(handle, &mut chain, changed, ports)?;
        }
    }
    let invocation = Invocation::new(
        actor.to_string(),
        call.command.as_str(),
        call.args.clone(),
        now,
        version,
    );
    let entry = Entry::Call {
        invocation,
        effect: effect_of(decision),
    };
    let seq = add(handle, &mut chain, entry, ports)?;
    Ok((seq, chain))
}

fn add(
    handle: &mut dyn LedgerHandle,
    chain: &mut Vec<Record>,
    entry: Entry,
    ports: &Ports,
) -> Result<u64, LedgerError> {
    let record = chain::append(chain, entry, ports.codec);
    handle.append(&record)?;
    let seq = record.seq();
    chain.push(record);
    Ok(seq)
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;

    use anyhow::Result;

    use super::*;
    use crate::app::chain::RecordCodec;
    use crate::app::ports::{ActorSource, Clock, LedgerStore, VersionSource};
    use crate::apps::plan::machine::machine;

    struct MemLedger {
        records: RefCell<Vec<Record>>,
        /// The line that cannot be parsed, if the ledger has one.
        unreadable: Option<usize>,
    }

    impl MemLedger {
        fn of(records: Vec<Record>) -> MemLedger {
            MemLedger {
                records: RefCell::new(records),
                unreadable: None,
            }
        }
    }

    struct MemHandle<'a> {
        records: &'a RefCell<Vec<Record>>,
        unreadable: Option<usize>,
    }

    impl LedgerHandle for MemHandle<'_> {
        fn records(&mut self) -> Result<Vec<Record>, LedgerError> {
            if let Some(line) = self.unreadable {
                return Err(LedgerError::Broken {
                    line,
                    reason: "not JSON".to_string(),
                });
            }
            Ok(self.records.borrow().clone())
        }

        fn append(&mut self, record: &Record) -> Result<(), LedgerError> {
            self.records.borrow_mut().push(record.clone());
            Ok(())
        }
    }

    impl LedgerStore for MemLedger {
        fn exists(&self) -> bool {
            true
        }

        fn create(&self) -> Result<(), LedgerError> {
            Ok(())
        }

        fn transact(
            &self,
            work: &mut dyn FnMut(&mut dyn LedgerHandle) -> Result<Outcome, LedgerError>,
        ) -> Result<Outcome, LedgerError> {
            work(&mut MemHandle {
                records: &self.records,
                unreadable: self.unreadable,
            })
        }
    }

    struct Fixed;

    impl Clock for Fixed {
        fn now(&self) -> String {
            "t".to_string()
        }
    }

    impl VersionSource for Fixed {
        fn app_version(&self) -> String {
            "v".to_string()
        }
    }

    impl ActorSource for Fixed {
        fn actor(&self) -> Result<Actor> {
            Actor::parse("ai:bot")
        }
    }

    impl RecordCodec for Fixed {
        fn hash(&self, seq: u64, prev: &str, _entry: &Entry) -> String {
            format!("{seq}:{prev}")
        }
    }

    #[test]
    fn a_run_started_inside_a_run_is_answered_unusable_at_once() {
        let ledger = MemLedger::of(Vec::new());
        let ports = Ports {
            ledger: &ledger,
            clock: &Fixed,
            version: &Fixed,
            actors: &Fixed,
            codec: &Fixed,
        };
        let inner = RefCell::new(None);
        let outer = Call {
            command: "outer".to_string(),
            args: Vec::new(),
            body: Body::Plain {
                execute: executor(|_actor, _at, _records| {
                    let nested = Call {
                        command: "nested".to_string(),
                        args: Vec::new(),
                        body: Body::Unresolved(ErrorInfo::new("x", "y", "z")),
                    };
                    *inner.borrow_mut() = Some(run(&nested, machine(), &ports));
                    Exec::Done(Done::default())
                }),
                ledger: LedgerUse::Sound,
            },
        };
        let outcome = run(&outer, machine(), &ports);
        assert!(matches!(outcome.result(), RunResult::Ok(_)));
        let nested = inner.borrow_mut().take().unwrap();
        assert_eq!(nested.actor(), "invalid");
        match nested.result() {
            RunResult::Unusable(error) => assert_eq!(
                error.what(),
                "a command started another run while it was running"
            ),
            other => panic!("expected unusable, got {other:?}"),
        }
        // The mark is gone once the outer run ends: another run goes through.
        let again = run(&outer, machine(), &ports);
        assert_eq!(again.record(), Some(2));
    }

    fn call_entry() -> Entry {
        Entry::Call {
            invocation: Invocation::new("ai:bot", "hello", Vec::new(), "t", "v"),
            effect: Effect::Unapplied(crate::domain::record::Status::Ok),
        }
    }

    /// Two records of which the second carries a hash that is not its own.
    fn broken_chain() -> Vec<Record> {
        let first = chain::append(&[], call_entry(), &Fixed);
        let second = Record::seal(
            2,
            first.hash().to_string(),
            call_entry(),
            "forged".to_string(),
        );
        vec![first, second]
    }

    /// A command that reads the ledger on a sound one only, and notes how many records it saw.
    fn reading(seen: &Cell<usize>) -> Call<'_> {
        Call {
            command: "read".to_string(),
            args: Vec::new(),
            body: Body::Plain {
                execute: executor(move |_actor, _at, records| {
                    seen.set(records.len());
                    Exec::Done(Done::default())
                }),
                ledger: LedgerUse::Sound,
            },
        }
    }

    /// A command that reads the ledger raw, and notes how many records it saw
    /// and what it was told of the chain.
    fn reading_raw<'a>(seen: &'a Cell<usize>, told: &'a Cell<Option<Verification>>) -> Call<'a> {
        Call {
            command: "read".to_string(),
            args: Vec::new(),
            body: Body::Raw {
                execute: raw_executor(move |_actor, records, verification| {
                    seen.set(records.len());
                    told.set(Some(*verification));
                    Exec::Done(Done::default())
                }),
            },
        }
    }

    fn ports_of(ledger: &MemLedger) -> Ports<'_> {
        Ports {
            ledger,
            clock: &Fixed,
            version: &Fixed,
            actors: &Fixed,
            codec: &Fixed,
        }
    }

    #[test]
    fn a_raw_run_reads_a_broken_chain_and_appends_nothing() {
        let ledger = MemLedger::of(broken_chain());
        let (seen, told) = (Cell::new(0), Cell::new(None));
        let outcome = run(&reading_raw(&seen, &told), machine(), &ports_of(&ledger));
        assert!(matches!(outcome.result(), RunResult::Ok(_)));
        assert_eq!(seen.get(), 2);
        // The executor is told where the chain breaks, and judges nothing.
        assert_eq!(told.get(), Some(Verification::BrokenAt { seq: 2 }));
        assert_eq!(outcome.record(), None);
        assert!(outcome.next().is_empty());
        assert_eq!(ledger.records.borrow().len(), 2);
    }

    #[test]
    fn a_sound_run_on_the_same_broken_chain_is_unusable_and_runs_nothing() {
        let ledger = MemLedger::of(broken_chain());
        let seen = Cell::new(0);
        let outcome = run(&reading(&seen), machine(), &ports_of(&ledger));
        assert!(matches!(outcome.result(), RunResult::Unusable(_)));
        assert_eq!(seen.get(), 0);
        assert_eq!(ledger.records.borrow().len(), 2);
    }

    #[test]
    fn a_raw_run_on_a_sound_ledger_is_recorded_as_usual() {
        let first = chain::append(&[], call_entry(), &Fixed);
        let ledger = MemLedger::of(vec![first]);
        let (seen, told) = (Cell::new(0), Cell::new(None));
        let outcome = run(&reading_raw(&seen, &told), machine(), &ports_of(&ledger));
        assert!(matches!(outcome.result(), RunResult::Ok(_)));
        assert_eq!(told.get(), Some(Verification::Sound));
        assert_eq!(outcome.record(), Some(2));
        assert_eq!(ledger.records.borrow().len(), 2);
    }

    #[test]
    fn a_raw_run_on_an_unparsable_ledger_fails_with_the_line_and_appends_nothing() {
        let mut ledger = MemLedger::of(Vec::new());
        ledger.unreadable = Some(3);
        let (seen, told) = (Cell::new(0), Cell::new(None));
        let outcome = run(&reading_raw(&seen, &told), machine(), &ports_of(&ledger));
        match outcome.result() {
            RunResult::Failed(failed) => {
                assert_eq!(
                    failed.error().what(),
                    "the ledger cannot be read: line 3 is not a record"
                );
                assert_eq!(failed.returncode(), 1);
                assert_eq!(
                    failed.data().pairs().get("broken_line"),
                    Some(&DataValue::Scalar(Scalar::Int(3)))
                );
            }
            other => panic!("expected failed, got {other:?}"),
        }
        assert_eq!(seen.get(), 0);
        assert_eq!(told.get(), None);
        assert_eq!(outcome.record(), None);
        assert!(ledger.records.borrow().is_empty());
        // Any other kind of run is unusable on it.
        let sound = run(&reading(&seen), machine(), &ports_of(&ledger));
        assert!(matches!(sound.result(), RunResult::Unusable(_)));
    }
}
