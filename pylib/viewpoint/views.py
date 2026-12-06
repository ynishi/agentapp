"""What a viewpoint is, read from the steps its subject went through.

The ledger keeps what each transition decided, not the viewpoint. This module
is the one place that turns a ``Subject`` into a viewpoint (``view_of``) and
says which viewpoints are in force (``in_force``). Each variant carries the
state it is in as its ``state`` field. Which fields a step is read for comes
from ``machine.PROPOSE_STEP.keeps`` and ``machine.REVISE_STEP.keeps``, the
names each transition declares that it keeps.
Pure: it reads only ``agentapp.domain`` types.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Iterable, Mapping, assert_never

from agentapp.domain.machine import Step, Subject
from viewpoint import machine


@dataclass(frozen=True)
class Proposed:
    """Proposed and not yet in force; ``proposed`` is the check waiting for a decision."""

    id: str
    title: str
    proposed: str
    state: str = field(default=machine.PROPOSED, init=False)


@dataclass(frozen=True)
class Active:
    id: str
    title: str
    check: str
    state: str = field(default=machine.ACTIVE, init=False)


@dataclass(frozen=True)
class Revising:
    """In force with ``check`` while ``proposed`` (a revision of it) waits for a decision."""

    id: str
    title: str
    check: str
    proposed: str
    state: str = field(default=machine.REVISING, init=False)


@dataclass(frozen=True)
class Rejected:
    id: str
    title: str
    state: str = field(default=machine.REJECTED, init=False)


@dataclass(frozen=True)
class Retired:
    id: str
    title: str
    state: str = field(default=machine.RETIRED, init=False)


@dataclass(frozen=True)
class Unreadable:
    """A subject whose steps do not make a viewpoint: what is wrong and how to go on.

    ``state`` is the state the subject is recorded in.
    """

    id: str
    state: str
    why: str
    fix: str


Readable = Proposed | Active | Revising | Rejected | Retired
Viewpoint = Readable | Unreadable


# What a step kept of the fields its transition keeps.

@dataclass(frozen=True)
class Kept:
    """Values that were kept, each a text: nothing is missing, so a subject that
    still does not read is in a state this does not read."""

    values: Mapping[str, str]


@dataclass(frozen=True)
class Missing:
    """The step kept fields, but not ``name`` as a text."""

    name: str


@dataclass(frozen=True)
class Bare:
    """The step kept no fields at all: it was written before transitions kept fields."""


def _kept(step: Step, names: tuple[str, ...]) -> Mapping[str, str | Missing | Bare]:
    """Each of ``names`` as ``step`` kept it: its text, ``Missing`` when it is not
    a text, or ``Bare`` when the step kept no fields at all.

    Each name is judged on its own, so a value the step did keep still reads
    when another is missing (a rejected viewpoint needs only its title).
    """
    if not step.fields.pairs:
        return dict.fromkeys(names, Bare())
    found: dict[str, str | Missing | Bare] = {}
    for name in names:
        value = step.fields.get(name)
        found[name] = value if isinstance(value, str) else Missing(name)
    return found


def view_of(subject: Subject) -> Viewpoint:
    """The viewpoint ``subject`` is, by one fold over its steps.

    Holds the title, the check in force and the check waiting for a decision,
    each as a text or as why it is not there (``Missing`` or ``Bare``).
    ``propose`` sets the title and the waiting check; ``revise`` sets the
    waiting check (a ledger written when ``revise`` led back to ``proposed``
    reads the same); ``adopt`` puts the waiting check in force, from
    ``proposed`` or from ``revising`` alike; ``decline``, ``reject`` and
    ``retire`` drop it. The state then says which variant it is. An
    ``Unreadable`` if a value that variant needs is not there, or the state is
    not one this reads.
    """
    title: str | Missing | Bare = Missing(machine.TITLE)
    forced: str | Missing | Bare = Missing(machine.CHECK)
    pending: str | Missing | Bare = Missing(machine.CHECK)
    for step in subject.steps:
        match step.transition:
            case machine.PROPOSE:
                kept = _kept(step, machine.PROPOSE_STEP.keeps)
                title, pending = kept[machine.TITLE], kept[machine.CHECK]
            case machine.REVISE:
                pending = _kept(step, machine.REVISE_STEP.keeps)[machine.CHECK]
            case machine.ADOPT:
                forced, pending = pending, Missing(machine.CHECK)
            case machine.DECLINE | machine.REJECT | machine.RETIRE:
                pending = Missing(machine.CHECK)

    def unreadable(why: Kept | Missing | Bare) -> Unreadable:
        """``Bare``: a step from before fields. ``Missing``, or ``Kept`` with a state
        this does not read: the state and the values disagree."""
        match why:
            case Bare():
                return Unreadable(
                    subject.id,
                    subject.state,
                    "the step that should have kept its title or check kept no fields: "
                    "it was written before transitions kept fields, so it cannot be read",
                    "propose it again if still wanted",
                )
            case Kept() | Missing():
                return Unreadable(
                    subject.id,
                    subject.state,
                    f"its state {subject.state!r} and the values its steps kept disagree, "
                    "or the state is unknown",
                    "the ledger is broken; run `audit verify`",
                )
            case unknown:
                assert_never(unknown)

    if not isinstance(title, str):
        return unreadable(title)
    match subject.state:
        case machine.PROPOSED:
            if not isinstance(pending, str):
                return unreadable(pending)
            return Proposed(subject.id, title, pending)
        case machine.ACTIVE:
            if not isinstance(forced, str):
                return unreadable(forced)
            return Active(subject.id, title, forced)
        case machine.REVISING:
            if not isinstance(forced, str):
                return unreadable(forced)
            if not isinstance(pending, str):
                return unreadable(pending)
            return Revising(subject.id, title, forced, pending)
        case machine.REJECTED:
            return Rejected(subject.id, title)
        case machine.RETIRED:
            return Retired(subject.id, title)
    return unreadable(Kept({machine.TITLE: title}))


def as_data(viewpoint: Readable) -> dict[str, str]:
    """``viewpoint`` as data: the fields of its variant, its ``state`` last.

    Each variant holds exactly the values it has, so the keys differ by
    variant, as a tagged union's do.
    """
    return asdict(viewpoint)


def viewpoints(subjects: Iterable[Subject]) -> tuple[Viewpoint, ...]:
    """Each subject as a viewpoint, in order; one that cannot be read is an ``Unreadable``."""
    return tuple(view_of(subject) for subject in subjects)


def in_force(viewpoints: Iterable[Viewpoint]) -> tuple[Active | Revising, ...]:
    """The viewpoints in force: the one place that decides which are.

    A viewpoint being revised stays in force with the check it had. An
    ``Unreadable`` is never claimed to be in force.
    """
    return tuple(v for v in viewpoints if isinstance(v, (Active, Revising)))
