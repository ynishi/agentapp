"""The single execution path: every run of every command goes through ``run``.

``run`` owns R5 (one exclusive transaction from reading to appending), R6 (one
call record per run, whatever the status), R7 (an app-changed record when the
app's version differs from the last record's), R14 (a missing, broken or
unreadable ledger makes the run unusable and nothing executes) and R10 (next
steps from the state after the run).

It knows nothing of Django's vocabulary. The caller resolves the command and
its arguments (steps 1 and 2) into a ``Call``: an error found before the lock
was taken, a command with no transition, or a command with a transition already
found in the machine and the kind of change it makes. Running the command and
saying what it did (``Done``, ``FailedRun`` or ``UnusableRun``) is the
executor's job (``management/adapt.py``); refusing it, changing a subject's
state and building the ``Outcome`` are ``run``'s.

Not recorded, because there is nothing to write them to or about: a run whose
ledger is missing or broken, and a run whose actor setting is malformed.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Protocol, assert_never

from agentapp.app.ports import (
    ActorSource,
    Clock,
    LedgerBroken,
    LedgerHandle,
    LedgerMissing,
    LedgerStore,
    SourceHasher,
)
from agentapp.domain.actor import Actor
from agentapp.domain.machine import (
    AtSubject,
    Machine,
    NoSubject,
    Numbered,
    Transition,
    fold,
    judge,
    next_steps,
    project,
)
from agentapp.domain.outcome import (
    AppliedRun,
    Done,
    ErrorInfo,
    FailedRun,
    NextStep,
    OkRun,
    Outcome,
    RefusedRun,
    StateChange,
    UnusableRun,
)
from agentapp.domain.plain import plain
from agentapp.domain.record import (
    AppChangedEntry,
    Applied,
    BrokenAt,
    CallEntry,
    Fields,
    Invocation,
    Record,
    TransitionRef,
    Unapplied,
    app_version_of,
    make_record,
    verify,
)
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor, StateDiffers
from agentapp.domain.subject_id import next_id

# What an executor gets: the actor and the ledger so far; one for a command tied
# to a transition also gets the subject the run acts on (``AtSubject``). It
# returns only what the command did: ``Done``, ``FailedRun`` or ``UnusableRun``.
# A refusal and a state change are ``run``'s to make, and so are the command,
# actor, next steps and record of the ``Outcome``.
Executor = Callable[[Actor, tuple[Record, ...]], Done | FailedRun | UnusableRun]
TiedExecutor = Callable[[Actor, AtSubject, tuple[Record, ...]], Done | FailedRun | UnusableRun]

INVALID_ACTOR = "invalid"


class Ports(Protocol):
    """The ports ``run`` needs; ``infra.runtime.Runtime`` has all of them."""

    ledger: LedgerStore
    clock: Clock
    hasher: SourceHasher
    actors: ActorSource


class LedgerUse(Enum):
    """How a run without a transition uses the ledger. Only built-in commands pick
    anything but ``SOUND``.

    - ``SOUND``: R14 applies; a missing or broken ledger makes the run unusable.
    - ``CREATE``: the ledger's directory is created before the lock is taken, so
      the command (``init``) can run where the ledger does not exist yet. It is
      recorded like any other run.
    - ``RAW``: R14 does not stop the run (``audit verify``). The executor is
      given the records even when their chain does not hold. A ledger that
      cannot be parsed never reaches the executor: the run is ``failed`` (exit
      1) with the line number. Either way nothing is appended to a broken
      ledger, because a record would be glued onto a bad line or extend a bad
      chain, so that run has no record number. A sound ledger is recorded as
      usual.
    """

    SOUND = "sound"
    CREATE = "create"
    RAW = "raw"


@dataclass(frozen=True)
class Unresolved:
    """Steps 1-2 failed: nothing runs, and the run is unusable with ``problem``."""

    problem: ErrorInfo


@dataclass(frozen=True)
class Plain:
    """A command with no transition: it runs, and no subject's state changes."""

    execute: Executor
    ledger: LedgerUse = LedgerUse.SOUND


# Each kind of change holds the transition already found in the machine, and
# ``fields``: the values the transition decided, taken from the parsed input
# (not from what ``handle`` returns). They go into the transition's record.

@dataclass(frozen=True)
class Creates:
    """A creating transition whose new subject's id ``run`` decides: the next id of ``ids``."""

    transition: Transition
    ids: Numbered
    fields: Fields = Fields()


@dataclass(frozen=True)
class CreatesNamed:
    """A creating transition whose new subject's id the caller gave as an argument."""

    transition: Transition
    subject: str
    fields: Fields = Fields()


@dataclass(frozen=True)
class Moves:
    """A transition of a subject that already exists."""

    transition: Transition
    subject: str
    fields: Fields = Fields()


Change = Creates | CreatesNamed | Moves


@dataclass(frozen=True)
class Changing:
    """A command tied to a transition. It always runs on a sound ledger (``SOUND``)."""

    execute: TiedExecutor
    change: Change


@dataclass(frozen=True)
class Call:
    """One resolved run: the command, its arguments as recorded, and what to do.

    Which ``body`` a run gets, and which ``Change``, is decided once where the
    call is built (``management``); ``run`` only matches on it.
    """

    command: str
    args: tuple[str, ...]
    body: Unresolved | Plain | Changing


# What ``run`` decided about one call. A run that applied a transition holds the
# one ``ref`` its result's state change, its record and its next steps are made
# from; any other run holds the subject it acted on, if it acted on one.

@dataclass(frozen=True)
class _Applied:
    result: AppliedRun
    ref: TransitionRef


@dataclass(frozen=True)
class _Stayed:
    result: OkRun | RefusedRun | FailedRun | UnusableRun
    at: AtSubject | NoSubject


_Decision = _Applied | _Stayed


# One run at a time per process. The lock is a thread lock, so a run in another
# thread waits as a run in another process waits on the file lock; ``_owner`` is
# the thread holding it, so a run started from inside a run in the same thread
# (which would wait for itself) is answered at once instead.
_lock = threading.Lock()
_owner: int | None = None


def unusable(command: str, actor: str, error: ErrorInfo) -> Outcome:
    return Outcome(command, actor, UnusableRun(error))


def run(call: Call, machine: Machine, ports: Ports) -> Outcome:
    """Run one call through the nine steps and return its Outcome."""
    global _owner
    if _owner == threading.get_ident():
        return unusable(call.command, INVALID_ACTOR, ErrorInfo(
            "a command started another run while it was running",
            "the ledger lock is held for the whole run, so a nested run would wait for itself",
            "do the work in one command, or call the other command from outside any command",
        ))
    with _lock:
        _owner = threading.get_ident()
        try:
            return _guarded(call, machine, ports)
        finally:
            _owner = None


def _guarded(call: Call, machine: Machine, ports: Ports) -> Outcome:
    try:
        actor = ports.actors.actor()
    except ValueError as exc:
        return unusable(call.command, INVALID_ACTOR, ErrorInfo(
            "the actor setting is malformed", str(exc),
            "set AGENTAPP_ACTOR to 'human:<name>' or 'ai:<name>', or unset it",
        ))
    try:
        if _ledger_use(call) is LedgerUse.CREATE:
            ports.ledger.create()
        with ports.ledger.transact() as handle:
            return _locked(call, machine, ports, actor, handle)
    except LedgerMissing:
        return unusable(call.command, str(actor), ErrorInfo(
            "the ledger does not exist", "the state directory or its ledger file is missing",
            "run the init command in the project root",
        ))
    except LedgerBroken as exc:
        return unusable(call.command, str(actor), _broken(str(exc)))
    except OSError as exc:
        return unusable(call.command, str(actor), ErrorInfo(
            "the ledger cannot be opened or written", f"{type(exc).__name__}: {exc}",
            "check that the state directory is writable and the disk has room, then run again",
        ))


def _ledger_use(call: Call) -> LedgerUse:
    """Only a ``Plain`` run picks its use; any other run needs a sound ledger."""
    match call.body:
        case Plain(ledger=ledger):
            return ledger
        case Unresolved() | Changing():
            return LedgerUse.SOUND
        case unknown:
            assert_never(unknown)


def _broken(detail: str) -> ErrorInfo:
    return ErrorInfo(
        "the ledger is broken or unreadable", detail,
        "run the audit verify command and repair the ledger before anything else",
        ("do not delete or edit the ledger to get past this",),
    )


def _locked(
    call: Call, machine: Machine, ports: Ports, actor: Actor, handle: LedgerHandle
) -> Outcome:
    reads_raw = _ledger_use(call) is LedgerUse.RAW
    try:
        records = handle.records()
    except LedgerBroken as exc:
        if not reads_raw:
            raise
        return _unreadable(call, actor, exc)
    check = verify(records)
    if isinstance(check, BrokenAt) and not reads_raw:
        return unusable(call.command, str(actor), _broken(
            f"record {check.seq} does not match its hash chain"
        ))
    decision = _decide(call, actor, tuple(records))
    if isinstance(check, BrokenAt):
        # A broken ledger is read, never appended to: no record, no next steps.
        return Outcome(call.command, str(actor), decision.result)
    seq = _append(handle, records, call, actor, ports, decision)
    return Outcome(
        call.command, str(actor), decision.result, _next(decision, machine, actor), seq
    )


def _next(decision: _Decision, machine: Machine, actor: Actor) -> tuple[NextStep, ...]:
    """R10: the steps after the run, for the subject it applied a transition to or named."""
    match decision:
        case _Applied(ref=ref):
            return next_steps(machine, ref.to_state, actor, ref.subject)
        case _Stayed(at=at):
            match at:
                case AtSubject(subject=subject, state=state):
                    return next_steps(machine, state, actor, subject)
                case NoSubject():
                    return ()
                case unknown:
                    assert_never(unknown)
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class UnreadableWire:
    """The data of a run whose ledger has a line that is not a record.

    It has ``broken_line`` where ``audit verify`` on a readable ledger has
    ``records`` and ``head`` or ``broken_record``; ``ok`` is the tag.
    """

    broken_line: int
    ok: bool = field(default=False, init=False)


def _unreadable(call: Call, actor: Actor, exc: LedgerBroken) -> Outcome:
    """A ``RAW`` run on a ledger with an unparsable line: failed, nothing appended."""
    error = ErrorInfo(
        f"the ledger cannot be read: line {exc.line} is not a record", exc.reason,
        "repair the ledger before anything else",
        ("do not delete or edit the ledger to get past this",),
    )
    data = plain(UnreadableWire(exc.line))
    return Outcome(call.command, str(actor), FailedRun(error, data=data))


def _decide(call: Call, actor: Actor, records: tuple[Record, ...]) -> _Decision:
    match call.body:
        case Unresolved(problem=problem):
            return _Stayed(UnusableRun(problem), NoSubject())
        case Plain(execute=execute):
            executed = execute(actor, records)
            match executed:
                case Done(text=text, data=data):
                    return _Stayed(OkRun(text, data), NoSubject())
                case FailedRun() | UnusableRun():
                    return _Stayed(executed, NoSubject())
                case unknown:
                    assert_never(unknown)
        case Changing(execute=execute, change=change):
            return _change(call.command, execute, change, actor, records)
        case unknown:
            assert_never(unknown)


def _target(change: Change, records: tuple[Record, ...]) -> AtSubject:
    """The subject the run acts on, with its state: the one place it is decided.

    A creating run that was given no id gets the next id of its prefix here, in
    the lock and before ``handle``, so the command reads it and never hands one
    back. The state is read from the ledger either way, and judging it is
    ``_change``'s.
    """
    match change:
        case Creates(ids=Numbered(prefix=prefix)):
            subject = next_id(project(records), prefix)
        case CreatesNamed(subject=subject) | Moves(subject=subject):
            pass
        case unknown:
            assert_never(unknown)
    return AtSubject(subject, fold(records, subject))


def _reported(change: Change, target: AtSubject) -> AtSubject | NoSubject:
    """The subject a refused or failed run reports, and so offers next steps for.

    A subject that ``run`` numbered for a creating run was not named by the
    caller, and nothing was created, so no next steps are offered for it.
    """
    match change:
        case Creates():
            return NoSubject()
        case CreatesNamed() | Moves():
            return target
        case unknown:
            assert_never(unknown)


def _change(
    command: str, execute: TiedExecutor, change: Change, actor: Actor, records: tuple[Record, ...]
) -> _Decision:
    """Step 6 before ``handle``, then the run: the one place the machine's verdict
    on a call is matched."""
    target = _target(change, records)
    match judge(target.state, change.transition, actor):
        case Allowed():
            pass
        case StateDiffers() | NeedsHuman() | NotForActor() as refused:
            return _Stayed(_refusal(command, refused), _reported(change, target))
        case unknown:
            assert_never(unknown)
    executed = execute(actor, target, records)
    match executed:
        case Done():
            return _apply(change, target, executed)
        case FailedRun() | UnusableRun():
            return _Stayed(executed, _reported(change, target))
        case unknown:
            assert_never(unknown)


def _refusal(name: str, verdict: StateDiffers | NeedsHuman | NotForActor) -> RefusedRun:
    """The ``RefusedRun`` of a verdict that refuses: the one place one is made.

    It decides nothing; ``_change`` has matched the verdict already.
    """
    fix = "take one of the allowed steps in next"
    match verdict:
        case StateDiffers(message):
            pass
        case NeedsHuman(message):
            fix = "a human must take this step; " + fix + " instead"
        case NotForActor(message):
            fix = "this step is for another kind of actor; " + fix
        case unknown:
            assert_never(unknown)
    return RefusedRun(ErrorInfo.refused(f"'{name}' is refused", message, fix))


def _apply(change: Change, target: AtSubject, done: Done) -> _Decision:
    """A successful run with a transition: write the transition at the target.

    ``_change`` has already judged it, and ``done.data`` is the command's own:
    it is not read here. This is the one place an ``AppliedRun`` is made, and
    its state change comes from the one ``ref`` it is recorded with.
    """
    transition = change.transition
    ref = TransitionRef(
        target.subject, transition.name, target.state, transition.to_state, change.fields
    )
    moved = StateChange(ref.subject, ref.from_state, ref.to_state)
    return _Applied(AppliedRun(done.text, done.data, moved), ref)


def _effect(decision: _Decision) -> Applied | Unapplied:
    """What the call record says the run did to the subjects."""
    match decision:
        case _Applied(ref=ref):
            return Applied(ref)
        case _Stayed(result=result):
            return Unapplied(result.STATUS)
        case unknown:
            assert_never(unknown)


def _append(
    handle: LedgerHandle,
    records: list[Record],
    call: Call,
    actor: Actor,
    ports: Ports,
    decision: _Decision,
) -> int:
    """Steps 5 and 8: the app-changed record when the version moved, then the call record."""
    now, version = ports.clock.now(), ports.hasher.app_version()
    chain = list(records)
    if chain:
        last = app_version_of(chain[-1])
        if last != version:
            changed = AppChangedEntry(str(actor), now, version, last)
            _add(handle, chain, make_record(chain, changed))
    invocation = Invocation(str(actor), call.command, call.args, now, version)
    record = make_record(chain, CallEntry(invocation, _effect(decision)))
    _add(handle, chain, record)
    return record.seq


def _add(handle: LedgerHandle, chain: list[Record], record: Record) -> None:
    handle.append(record)
    chain.append(record)


__all__ = [
    "Call", "Change", "Changing", "Creates", "CreatesNamed", "Executor", "LedgerUse",
    "Moves", "Plain", "Ports", "TiedExecutor", "Unresolved", "run", "unusable",
]
