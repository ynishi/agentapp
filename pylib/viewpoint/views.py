"""What a viewpoint is, read from the steps its subject went through.

The ledger keeps what each transition decided, not the viewpoint. This module
is the one place that turns a ``Subject`` into a viewpoint (``view_of``), names
its state (``state_of``) and says which viewpoints are in force (``in_force``).
Pure: it reads only ``agentapp.domain`` types.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable

from agentapp.domain.machine import Step, Subject
from viewpoint import machine


@dataclass(frozen=True)
class Proposed:
    """Proposed and not yet in force; ``proposed`` is the check waiting for a decision."""

    id: str
    title: str
    proposed: str


@dataclass(frozen=True)
class Active:
    id: str
    title: str
    check: str


@dataclass(frozen=True)
class Revising:
    """In force with ``check`` while ``proposed`` (a revision of it) waits for a decision."""

    id: str
    title: str
    check: str
    proposed: str


@dataclass(frozen=True)
class Rejected:
    id: str
    title: str


@dataclass(frozen=True)
class Retired:
    id: str
    title: str


@dataclass(frozen=True)
class Unreadable:
    """A subject whose steps do not make a viewpoint: what is wrong and how to go on.

    ``state`` is the state the subject is recorded in.
    """

    id: str
    state: str
    why: str
    fix: str


Viewpoint = Proposed | Active | Revising | Rejected | Retired | Unreadable


def _text(step: Step, name: str) -> str | None:
    value = step.fields.get(name)
    return value if isinstance(value, str) else None


def view_of(subject: Subject) -> Viewpoint:
    """The viewpoint ``subject`` is, by one fold over its steps.

    Holds the title, the check in force and the check waiting for a decision.
    ``propose`` sets the title and the waiting check; ``revise`` sets the waiting
    check (a ledger written when ``revise`` led back to ``proposed`` reads the
    same); ``adopt`` puts the waiting check in force, from ``proposed`` or from
    ``revising`` alike; ``decline``, ``reject`` and ``retire`` drop it. The
    state then says which variant it is. An ``Unreadable`` if a value that
    variant needs was never kept, or the state is not one this reads.
    """
    title: str | None = None
    forced: str | None = None
    pending: str | None = None
    # Whether the step that supplied each value kept no fields at all.
    title_bare = pending_bare = forced_bare = False
    for step in subject.steps:
        bare = not step.fields.pairs
        match step.transition:
            case machine.PROPOSE:
                title, pending = _text(step, "title"), _text(step, "check")
                title_bare, pending_bare = bare, bare
            case machine.REVISE:
                pending, pending_bare = _text(step, "check"), bare
            case machine.ADOPT:
                forced, forced_bare = pending, pending_bare
                pending, pending_bare = None, False
            case machine.DECLINE | machine.REJECT | machine.RETIRE:
                pending, pending_bare = None, False

    def unreadable(missing_was_bare: bool) -> Unreadable:
        if missing_was_bare:
            return Unreadable(
                subject.id,
                subject.state,
                "the step that should have kept its title or check kept no fields: "
                "it was written before transitions kept fields, so it cannot be read",
                "propose it again if still wanted",
            )
        return Unreadable(
            subject.id,
            subject.state,
            f"its state {subject.state!r} and the values its steps kept disagree, "
            "or the state is unknown",
            "the ledger is broken; run `audit verify`",
        )

    if title is None:
        return unreadable(title_bare)
    match subject.state:
        case machine.PROPOSED:
            if pending is not None:
                return Proposed(subject.id, title, pending)
            return unreadable(pending_bare)
        case machine.ACTIVE:
            if forced is not None:
                return Active(subject.id, title, forced)
            return unreadable(forced_bare)
        case machine.REVISING:
            if forced is None:
                return unreadable(forced_bare)
            if pending is None:
                return unreadable(pending_bare)
            return Revising(subject.id, title, forced, pending)
        case machine.REJECTED:
            return Rejected(subject.id, title)
        case machine.RETIRED:
            return Retired(subject.id, title)
    return unreadable(False)


def state_of(viewpoint: Viewpoint) -> str:
    """The name of the state ``viewpoint`` is in: the one place a variant is named."""
    match viewpoint:
        case Proposed():
            return machine.PROPOSED
        case Active():
            return machine.ACTIVE
        case Revising():
            return machine.REVISING
        case Rejected():
            return machine.REJECTED
        case Retired():
            return machine.RETIRED
        case Unreadable(state=state):
            return state


def as_data(viewpoint: Viewpoint) -> dict[str, str]:
    """``viewpoint`` as data: the fields of its variant, and its ``state``.

    The one place a variant becomes keys. Each variant holds exactly the values
    it has, so the keys differ by variant, as a tagged union's do.
    """
    return {**asdict(viewpoint), "state": state_of(viewpoint)}


def viewpoints(subjects: Iterable[Subject]) -> tuple[Viewpoint, ...]:
    """Each subject as a viewpoint, in order; one that cannot be read is an ``Unreadable``."""
    return tuple(view_of(subject) for subject in subjects)


def in_force(viewpoints: Iterable[Viewpoint]) -> tuple[Active | Revising, ...]:
    """The viewpoints in force: the one place that decides which are.

    A viewpoint being revised stays in force with the check it had. An
    ``Unreadable`` is never claimed to be in force.
    """
    return tuple(v for v in viewpoints if isinstance(v, (Active, Revising)))
