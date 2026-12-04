"""Outcome: the result of one run, its exit code and its JSON envelope."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from agentapp.domain.actor import ActorKind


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
    """A transition reachable from the state after a run, and who may take it."""

    command: str
    transition: str
    actors: tuple[ActorKind, ...]
    allowed: bool
    effect: str
    needs: str | None = None

    def to_dict(self) -> dict[str, Any]:
        kinds = sorted(kind.value for kind in self.actors)
        actor = kinds[0] if len(kinds) == 1 else "any"
        out: dict[str, Any] = {
            "command": self.command,
            "transition": self.transition,
            "actor": actor,
            "allowed": self.allowed,
            "effect": self.effect,
        }
        if self.needs is not None:
            out["needs"] = self.needs
        return out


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


def to_envelope(outcome: Outcome) -> dict[str, Any]:
    return {
        "status": outcome.status.value,
        "command": outcome.command,
        "actor": outcome.actor,
        "text": outcome.text,
        "data": dict(outcome.data),
        "state": outcome.state.to_dict() if outcome.state else None,
        "next": [step.to_dict() for step in outcome.next],
        "error": outcome.error.to_dict() if outcome.error else None,
        "record": outcome.record,
    }


def to_json(outcome: Outcome) -> str:
    """R9 (domain part): the envelope as one deterministic JSON object."""
    return json.dumps(
        to_envelope(outcome), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )
