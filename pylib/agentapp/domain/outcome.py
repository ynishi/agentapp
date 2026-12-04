"""Outcome: the result of one run and its exit code.

Only domain values live here. The JSON envelope an outcome is printed as is
made in ``management/envelope.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from agentapp.domain.actor import ActorKind
from agentapp.domain.refusal import RefusalReason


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
    one. ``reason`` is why the running actor may not take it, ``None`` when it
    may. How a step is spelled as a command is not known here.
    """

    transition: str
    subject: str | None
    actors: tuple[ActorKind, ...]
    effect: str
    reason: RefusalReason | None = None

    @property
    def allowed(self) -> bool:
        return self.reason is None

    @property
    def needs_human(self) -> bool:
        """A human may take it and the running actor is not one."""
        return self.reason is RefusalReason.NEEDS_HUMAN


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "what": self.what,
            "why": self.why,
            "fix": self.fix,
            "dont": list(self.dont),
        }


@dataclass(frozen=True)
class StateChange:
    subject: str
    from_state: str | None
    to_state: str

    def to_dict(self) -> dict[str, Any]:
        return {"subject": self.subject, "from": self.from_state, "to": self.to_state}


@dataclass(frozen=True)
class Outcome:
    status: Status
    command: str
    actor: str
    text: str = ""
    data: Mapping[str, Any] = field(default_factory=dict)
    state: StateChange | None = None
    next: tuple[NextStep, ...] = ()
    error: ErrorInfo | None = None
    record: int | None = None
    returncode: int = 1  # used only when status is FAILED


def exit_code(outcome: Outcome) -> int:
    """R8: ok 0, refused 1, failed its own returncode (default 1), unusable 2.

    A failed run never exits 0: a returncode of 0 would read as success, so it
    becomes 1.
    """
    if outcome.status is Status.OK:
        return 0
    if outcome.status is Status.REFUSED:
        return 1
    if outcome.status is Status.FAILED:
        return outcome.returncode or 1
    return 2
