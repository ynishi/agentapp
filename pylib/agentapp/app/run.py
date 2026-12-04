"""The single execution path: every run of every command goes through ``run``.

``run`` owns R5 (one exclusive transaction from reading to appending), R6 (one
call record per run, whatever the status), R7 (an app-changed record when the
app's version differs from the last record's), R14 (a missing, broken or
unreadable ledger makes the run unusable and nothing executes) and R10 (next
steps from the state after the run).

It knows nothing of Django's vocabulary. The caller resolves the command and
its arguments (steps 1 and 2) into a ``Call``: either a ready executor, or an
error found before the lock was taken. Running the command and saying what it
did (``Done``, ``FailedRun`` or ``UnusableRun``) is the executor's job
(``management/adapt.py``); refusing it, changing a subject's state and building
the ``Outcome`` are ``run``'s.

Not recorded, because there is nothing to write them to or about: a run whose
ledger is missing or broken, and a run whose actor setting is malformed.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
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
from agentapp.domain.machine import Machine, fold, judge, next_steps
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
from agentapp.domain.record import (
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


@dataclass(frozen=True)
class Call:
    """One resolved run. ``problem`` is set instead of ``execute`` when steps 1-2 failed.

    ``transition`` and ``subject`` come from the command's ``for_ai`` mark and
    its parsed arguments. A transition that creates a subject may leave
    ``subject`` unset; the executor's data must then carry ``"subject"``.

    Two opt-ins, used only by built-in commands:

    - ``creates_ledger``: the ledger's directory is created before the lock is
      taken, so the command (``init``) can run where the ledger does not exist
      yet. It is recorded like any other run.
    - ``reads_raw``: R14 does not stop the run (``audit verify``). The executor
      is given the records even when their chain does not hold. A ledger that
      cannot be parsed never reaches the executor: the run is ``failed`` (exit
      1) with the line number. Either way nothing is appended to a broken
      ledger, because a record would be glued onto a bad line or extend a bad
      chain, so that run has no record number. A sound ledger is recorded as
      usual.

    ``fields`` are the values the transition decided, taken from the parsed
    input (not from what ``handle`` returns). They go into the transition's
    record when it is applied; a run with no transition does not use them.
    """

    command: str
    args: tuple[str, ...]
    execute: Executor | None = None
    problem: ErrorInfo | None = None
    transition: str | None = None
    subject: str | None = None
    creates_ledger: bool = False
    reads_raw: bool = False
    fields: Fields = Fields()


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
        if call.creates_ledger and call.problem is None:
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


def _broken(detail: str) -> ErrorInfo:
    return ErrorInfo(
        "the ledger is broken or unreadable", detail,
        "run the audit verify command and repair the ledger before anything else",
        ("do not delete or edit the ledger to get past this",),
    )


def _locked(
    call: Call, machine: Machine, ports: Ports, actor: Actor, handle: LedgerHandle
) -> Outcome:
    try:
        records = handle.records()
    except LedgerBroken as exc:
        if not call.reads_raw:
            raise
        return _unreadable(call, actor, exc)
    check = verify(records)
    if not check.ok and not call.reads_raw:
        return unusable(call.command, str(actor), _broken(
            f"record {check.broken_seq} does not match its hash chain"
        ))
    decision = _decide(call, machine, actor, tuple(records))
    if not check.ok:
        # A broken ledger is read, never appended to: no record, no next steps.
        return Outcome(call.command, str(actor), decision.result)
    seq = _append(handle, records, call, actor, ports, decision)
    steps = ()
    if decision.subject is not None:
        steps = next_steps(machine, decision.state, actor, decision.subject)
    return Outcome(call.command, str(actor), decision.result, steps, seq)


def _unreadable(call: Call, actor: Actor, exc: LedgerBroken) -> Outcome:
    """A ``reads_raw`` run on a ledger with an unparsable line: failed, nothing appended."""
    error = ErrorInfo(
        f"the ledger cannot be read: line {exc.line} is not a record", exc.reason,
        "repair the ledger before anything else",
        ("do not delete or edit the ledger to get past this",),
    )
    data = {"ok": False, "broken_line": exc.line}
    return Outcome(call.command, str(actor), FailedRun(error, data=data))


def _decide(
    call: Call, machine: Machine, actor: Actor, records: tuple[Record, ...]
) -> _Decision:
    if call.problem is not None or call.execute is None:
        return _Decision(UnusableRun(call.problem or _no_executor()))
    state = fold(records, call.subject) if call.subject else None
    if call.transition is not None:
        refused = _gate(call, machine, actor, state)
        if refused is not None:
            return _Decision(refused, subject=call.subject, state=state)
    executed = call.execute(actor, state, records)
    match executed:
        case Done(text=text, data=data):
            if call.transition is None:
                return _Decision(OkRun(text, data, None), subject=call.subject, state=state)
            return _apply(call, machine, actor, records, executed, state)
        case FailedRun() | UnusableRun():
            return _Decision(executed, subject=call.subject, state=state)
        case unknown:
            assert_never(unknown)


def _no_executor() -> ErrorInfo:
    return ErrorInfo("the command has nothing to run", "no executor", "report this as a bug")


def _gate(
    call: Call, machine: Machine, actor: Actor, state: str | None
) -> RefusedRun | UnusableRun | None:
    """Step 6 before ``handle``: the result when the run must not go on, else ``None``.

    This is the one place a ``RefusedRun`` is made.
    """
    name = call.command
    transition = machine.find(call.transition or "")
    if transition is None:
        return UnusableRun(ErrorInfo(
            f"'{name}' is tied to the transition '{call.transition}', which the machine lacks",
            "the app's machine and its commands disagree",
            f"add '{call.transition}' to the machine, or tie '{name}' to a transition it has",
        ))
    if call.subject is None and not transition.creates:
        return UnusableRun(ErrorInfo(
            f"'{name}' changes '{transition.name}' but names no subject",
            "a transition that does not create a subject needs one",
            f"tie '{name}' to the argument that holds the subject's id",
        ))
    fix = "take one of the allowed steps in next"
    match judge(machine, state, transition, actor):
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
    call: Call, machine: Machine, actor: Actor, records: tuple[Record, ...],
    done: Done, before: str | None,
) -> _Decision:
    """A successful run with a transition: find the subject, write the transition.

    ``before`` is the state of the subject the call named, if it named one. A
    subject the command named only after it ran (one it created) is judged
    then: creating a subject that already exists would overwrite its state.
    This is the one place an ``OkRun`` with a state change is made.
    """
    transition = machine.find(call.transition or "")
    subject = call.subject or done.data.get("subject")
    if transition is None or not isinstance(subject, str) or not subject:
        return _Decision(UnusableRun(ErrorInfo(
            f"'{call.command}' ran but did not say which subject it created",
            "a command that creates a subject must name it in its data under 'subject'",
            "put the new subject's id under 'subject' in the data the command returns",
        )), subject=call.subject, state=before)
    state = before if call.subject else fold(records, subject)
    match judge(machine, state, transition, actor):
        case Allowed():
            change = StateChange(subject, state, transition.to_state)
            ref = TransitionRef(
                subject, transition.name, state, transition.to_state, call.fields
            )
            ok = OkRun(done.text, done.data, change)
            return _Decision(ok, ref, subject, transition.to_state)
        case StateDiffers(message) | NeedsHuman(message) | NotForActor(message):
            return _Decision(UnusableRun(ErrorInfo(
                f"'{call.command}' named the subject '{subject}', which already exists",
                message,
                "give each new subject an id that no record names yet",
            )), subject=call.subject, state=before)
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


__all__ = ["Call", "Executor", "Ports", "run", "unusable"]
