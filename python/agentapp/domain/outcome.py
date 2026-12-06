"""Outcome: the result of one run and its exit code.

Only domain values live here. The JSON envelope an outcome is printed as is
made in ``management/envelope.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, ClassVar, Mapping, assert_never

from agentapp.domain.actor import ActorKind
from agentapp.domain.refusal import Allowed, StepVerdict


class Status(Enum):
    OK = "ok"
    REFUSED = "refused"
    FAILED = "failed"
    UNUSABLE = "unusable"


REFUSED_DONT: tuple[str, ...] = (
    "do not write the ledger directly",
    "do not claim a different actor",
)


@dataclass(frozen=True)
class NextStep:
    """A transition reachable from the state after a run, and who may take it.

    ``subject`` is the subject it would act on, ``None`` for a step that creates
    one. ``verdict`` says whether the running actor may take it and, if not,
    why (it needs a human, or it is for another kind of actor). How a step is
    spelled as a command is not known here.
    """

    transition: str
    subject: str | None
    actors: tuple[ActorKind, ...]
    effect: str
    verdict: StepVerdict = Allowed()


@dataclass(frozen=True)
class ErrorInfo:
    what: str
    why: str
    fix: str
    dont: tuple[str, ...] = ()

    @classmethod
    def refused(cls, what: str, why: str, fix: str) -> ErrorInfo:
        """An error for a refusal, carrying the default entries in ``dont``."""
        return cls(what, why, fix, REFUSED_DONT)


@dataclass(frozen=True)
class StateChange:
    subject: str
    from_state: str | None
    to_state: str


@dataclass(frozen=True)
class Done:
    """What an executor returns when the command succeeded.

    It carries no state change: ``run`` turns it into an ``OkRun``, or into an
    ``AppliedRun`` with the state change it decides itself when it applies a
    transition.
    """

    text: str = ""
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OkRun:
    """The run succeeded and applied no transition: no subject's state changed.

    Built by ``run`` only, from an executor's ``Done``.
    """

    STATUS: ClassVar[Status] = Status.OK
    text: str
    data: Mapping[str, Any]


@dataclass(frozen=True)
class AppliedRun:
    """The run succeeded and applied a transition: ``state`` is the change it made.

    Built by ``run`` only, in the one place it applies a transition.
    """

    STATUS: ClassVar[Status] = Status.OK
    text: str
    data: Mapping[str, Any]
    state: StateChange


@dataclass(frozen=True)
class RefusedRun:
    """The machine refused the transition for this actor; ``handle`` did not run.

    Built by ``run`` only, when it judges the transition.
    """

    STATUS: ClassVar[Status] = Status.REFUSED
    error: ErrorInfo


@dataclass(frozen=True)
class FailedRun:
    """The command ran and failed. ``returncode`` is the exit code it asked for.

    ``text`` is what the command wrote before it failed (to ``self.stdout`` or
    with ``print``), kept so the envelope does not lose it.
    """

    STATUS: ClassVar[Status] = Status.FAILED
    error: ErrorInfo
    returncode: int = 1
    data: Mapping[str, Any] = field(default_factory=dict)
    text: str = ""


@dataclass(frozen=True)
class UnusableRun:
    """The command could not be run as it is: resolving, the ledger or the app is wrong."""

    STATUS: ClassVar[Status] = Status.UNUSABLE
    error: ErrorInfo


RunResult = OkRun | AppliedRun | RefusedRun | FailedRun | UnusableRun


@dataclass(frozen=True)
class Outcome:
    """One run: what every kind of result has, and the result itself.

    ``next`` is set when the run has a subject, and ``record`` when the run was
    appended to the ledger; either may be missing whatever the result.
    """

    command: str
    actor: str
    result: RunResult
    next: tuple[NextStep, ...] = ()
    record: int | None = None

    @property
    def status(self) -> Status:
        return self.result.STATUS


def exit_code(result: RunResult) -> int:
    """R8: ok 0, refused 1, failed its own returncode (default 1), unusable 2.

    A failed run never exits 0: a returncode of 0 would read as success, so it
    becomes 1.
    """
    match result:
        case OkRun() | AppliedRun():
            return 0
        case RefusedRun():
            return 1
        case FailedRun(returncode=code):
            return code or 1
        case UnusableRun():
            return 2
        case unknown:
            assert_never(unknown)
