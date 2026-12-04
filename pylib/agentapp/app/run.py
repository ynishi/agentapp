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
from agentapp.domain.machine import Machine, Transition, fold, judge, next_steps
from agentapp.domain.outcome import (
    Done,
    ErrorInfo,
    FailedRun,
    OkRun,
    Outcome,
    RefusedRun,
    RunResult,
    StateChange,
    Status,
    UnusableRun,
)
from agentapp.domain.plain import plain
from agentapp.domain.record import (
    BrokenAt,
    Fields,
    Invocation,
    Record,
    RecordKind,
    TransitionRef,
    make_record,
    verify,
)
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor, StateDiffers

# What the executor gets: the actor, the subject's state before the run, and the
# ledger so far. It returns only what the command did: ``Done``, ``FailedRun`` or
# ``UnusableRun``. A refusal and a state change are ``run``'s to make, and so are
# the command, actor, next steps and record of the ``Outcome``.
Executor = Callable[[Actor, str | None, tuple[Record, ...]], Done | FailedRun | UnusableRun]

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
    """A creating transition; the executor's data names the new subject under ``"subject"``."""

    transition: Transition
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

    execute: Executor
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


@dataclass(frozen=True)
class _Decision:
    result: RunResult
    ref: TransitionRef | None = None
    subject: str | None = None
    state: str | None = None  # the subject's state after the run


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
    steps = ()
    if decision.subject is not None:
        steps = next_steps(machine, decision.state, actor, decision.subject)
    return Outcome(call.command, str(actor), decision.result, steps, seq)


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
            return _Decision(UnusableRun(problem))
        case Plain(execute=execute):
            executed = execute(actor, None, records)
            match executed:
                case Done(text=text, data=data):
                    return _Decision(OkRun(text, data, None))
                case FailedRun() | UnusableRun():
                    return _Decision(executed)
                case unknown:
                    assert_never(unknown)
        case Changing(execute=execute, change=change):
            return _change(call.command, execute, change, actor, records)
        case unknown:
            assert_never(unknown)


def _named(change: Change) -> str | None:
    """The subject the call named before running; ``None`` when the command names it after."""
    match change:
        case Creates():
            return None
        case CreatesNamed(subject=subject) | Moves(subject=subject):
            return subject
        case unknown:
            assert_never(unknown)


def _change(
    command: str, execute: Executor, change: Change, actor: Actor, records: tuple[Record, ...]
) -> _Decision:
    subject = _named(change)
    state = fold(records, subject) if subject else None
    refused = _gate(command, change.transition, actor, state)
    if refused is not None:
        return _Decision(refused, subject=subject, state=state)
    executed = execute(actor, state, records)
    match executed:
        case Done():
            return _apply(command, change, actor, records, executed, state)
        case FailedRun() | UnusableRun():
            return _Decision(executed, subject=subject, state=state)
        case unknown:
            assert_never(unknown)


def _gate(
    name: str, transition: Transition, actor: Actor, state: str | None
) -> RefusedRun | None:
    """Step 6 before ``handle``: the refusal when the run must not go on, else ``None``.

    This is the one place a ``RefusedRun`` is made.
    """
    fix = "take one of the allowed steps in next"
    match judge(state, transition, actor):
        case Allowed():
            return None
        case StateDiffers(message):
            pass
        case NeedsHuman(message):
            fix = "a human must take this step; " + fix + " instead"
        case NotForActor(message):
            fix = "this step is for another kind of actor; " + fix
        case unknown:
            assert_never(unknown)
    return RefusedRun(ErrorInfo.refused(f"'{name}' is refused", message, fix))


def _apply(
    command: str, change: Change, actor: Actor, records: tuple[Record, ...],
    done: Done, before: str | None,
) -> _Decision:
    """A successful run with a transition: find the subject, write the transition.

    ``before`` is the state of the subject the call named, if it named one; the
    gate has already judged that. A subject the command named only after it
    ran (``Creates``) is judged then: creating a subject that already exists
    would overwrite its state. This is the one place an ``OkRun`` with a state
    change is made.
    """
    transition = change.transition
    match change:
        case CreatesNamed(subject=subject) | Moves(subject=subject):
            state = before
        case Creates():
            named = done.data.get("subject")
            if not isinstance(named, str) or not named:
                return _Decision(UnusableRun(ErrorInfo(
                    f"'{command}' ran but did not say which subject it created",
                    "a command that creates a subject must name it in its data under 'subject'",
                    "put the new subject's id under 'subject' in the data the command returns",
                )), state=before)
            subject, state = named, fold(records, named)
            match judge(state, transition, actor):
                case Allowed():
                    pass
                case StateDiffers(message) | NeedsHuman(message) | NotForActor(message):
                    return _Decision(UnusableRun(ErrorInfo(
                        f"'{command}' named the subject '{subject}', which already exists",
                        message,
                        "give each new subject an id that no record names yet",
                    )), state=before)
                case unknown:
                    assert_never(unknown)
        case unknown:
            assert_never(unknown)
    moved = StateChange(subject, state, transition.to_state)
    ref = TransitionRef(subject, transition.name, state, transition.to_state, change.fields)
    return _Decision(OkRun(done.text, done.data, moved), ref, subject, transition.to_state)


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
    if chain and chain[-1].invocation.app_version != version:
        changed = Invocation(
            str(actor), "app-changed", (), now, version, chain[-1].invocation.app_version
        )
        _add(handle, chain, make_record(chain, RecordKind.APP_CHANGED, changed, Status.OK))
    invocation = Invocation(str(actor), call.command, call.args, now, version)
    record = make_record(
        chain, RecordKind.CALL, invocation, decision.result.STATUS, decision.ref
    )
    _add(handle, chain, record)
    return record.seq


def _add(handle: LedgerHandle, chain: list[Record], record: Record) -> None:
    handle.append(record)
    chain.append(record)


__all__ = [
    "Call", "Change", "Changing", "Creates", "CreatesNamed", "Executor", "LedgerUse",
    "Moves", "Plain", "Ports", "Unresolved", "run", "unusable",
]
