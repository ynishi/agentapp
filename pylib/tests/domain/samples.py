"""Shared sample values for the domain tests: a small plan machine and records."""

from __future__ import annotations

from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.machine import Machine, Transition
from agentapp.domain.outcome import Status
from agentapp.domain.record import (
    Invocation,
    Record,
    RecordKind,
    TransitionRef,
    make_record,
)

AI = Actor(ActorKind.AI, "bot")
HUMAN = Actor(ActorKind.HUMAN, "alice")
BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
ONLY_HUMAN = frozenset({ActorKind.HUMAN})

PLAN = Machine(
    states=("draft", "proposed", "approved", "doing", "done"),
    transitions=(
        Transition("new", (), "draft", BOTH),
        Transition("propose", ("draft",), "proposed", BOTH),
        Transition("approve", ("proposed",), "approved", ONLY_HUMAN),
        Transition("reject", ("proposed",), "draft", ONLY_HUMAN),
        Transition("start", ("approved",), "doing", BOTH),
        Transition("done", ("doing",), "done", BOTH),
    ),
)


def invocation(command: str = "new", actor: Actor = AI) -> Invocation:
    return Invocation(str(actor), command, ("P-1",), "2026-01-01T00:00:00Z", "v1")


def chain(*steps: tuple[str, str | None, str, Status]) -> list[Record]:
    """Build a valid chain from (command, from_state, to_state, status) steps."""
    records: list[Record] = []
    for command, from_state, to_state, status in steps:
        ref = TransitionRef("P-1", command, from_state, to_state)
        records.append(
            make_record(
                records, RecordKind.CALL, invocation(command), status,
                ref if status is Status.OK else None,
            )
        )
    return records


HAPPY = (
    ("new", None, "draft", Status.OK),
    ("propose", "draft", "proposed", Status.OK),
    ("approve", "proposed", "approved", Status.OK),
)
