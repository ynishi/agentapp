"""Machine: states and transitions, folding state from records, and judging."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from agentapp.domain.actor import Actor, ActorKind, human_only
from agentapp.domain.outcome import NextStep, Status
from agentapp.domain.record import Fields, Record, Scalar
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor, StateDiffers, Verdict


@dataclass(frozen=True)
class Transition:
    """``from_states`` empty means the transition creates a new subject."""

    name: str
    from_states: tuple[str, ...]
    to_state: str
    actors: frozenset[ActorKind]

    @property
    def creates(self) -> bool:
        return not self.from_states

    @property
    def human_only(self) -> bool:
        """Only a person may take it: the decision the record must show was a human's."""
        return human_only(self.actors)


@dataclass(frozen=True)
class Machine:
    states: tuple[str, ...]
    transitions: tuple[Transition, ...]

    def find(self, name: str) -> Transition | None:
        return next((t for t in self.transitions if t.name == name), None)


def work_order(machine: Machine) -> tuple[tuple[str, ...], tuple[Transition, ...]]:
    """States and transitions in the order work meets them (ties in declaration order)."""
    states: list[str] = []
    ordered: list[Transition] = [t for t in machine.transitions if t.creates]
    queue = [t.to_state for t in ordered]
    while queue:
        state = queue.pop(0)
        if state in states:
            continue
        states.append(state)
        for transition in machine.transitions:
            if state in transition.from_states and transition not in ordered:
                ordered.append(transition)
                queue.append(transition.to_state)
    ordered += [t for t in machine.transitions if t not in ordered]
    states += [s for s in machine.states if s not in states]
    return tuple(states), tuple(ordered)


@dataclass(frozen=True)
class AllowedTransition:
    transition: Transition
    verdict: Verdict


def applied(record: Record) -> bool:
    """The record applied a transition: a successful call that names one."""
    return record.transition is not None and record.status is Status.OK


@dataclass(frozen=True)
class Step:
    """A TransitionRef without the subject, stacked inside a subject."""

    transition: str
    from_state: str | None
    to_state: str
    fields: Fields


@dataclass(frozen=True)
class Subject:
    """A subject as the ledger leaves it: its state and the steps that led to it.

    ``steps`` are the applied transitions, oldest first. A reader that needs
    more than the latest value of a field (a check in force and one proposed,
    say) reads the steps itself.
    """

    id: str
    state: str
    steps: tuple[Step, ...]

    @property
    def last_kept(self) -> Fields:
        """For each field, the value the last step that kept it left, whatever it means."""
        kept: dict[str, Scalar] = {}
        for step in self.steps:
            kept.update(step.fields.as_dict())
        return Fields.of(kept)


def project(records: Iterable[Record]) -> tuple[Subject, ...]:
    """R2: fold the records into the subjects that exist, in order of first appearance.

    Only applied transitions are read. Each one adds a ``Step`` to its subject,
    in order; a subject's state is the ``to_state`` of its last step.
    This is the one place records are folded into subjects.
    """
    stacked: dict[str, list[Step]] = {}
    for record in records:
        ref = record.transition
        if ref is None or not applied(record):
            continue
        stacked.setdefault(ref.subject, []).append(
            Step(ref.transition, ref.from_state, ref.to_state, ref.fields)
        )
    return tuple(
        Subject(subject, steps[-1].to_state, tuple(steps)) for subject, steps in stacked.items()
    )


def fold(records: Iterable[Record], subject: str) -> str | None:
    """The subject's state, derived from the records; ``None`` if it has none."""
    return next((s.state for s in project(records) if s.id == subject), None)


def subjects(records: Iterable[Record]) -> tuple[str, ...]:
    """The subjects that exist (have an applied transition), in order of first appearance."""
    return tuple(s.id for s in project(records))


def _state_fits(transition: Transition, state: str | None) -> bool:
    if transition.creates:
        return state is None
    return state is not None and state in transition.from_states


def _verdict(transition: Transition, state: str | None, actor: Actor) -> Verdict:
    """The one place that decides whether ``actor`` may take ``transition`` from ``state``.

    "Only a person may" is ``human_only``, the same answer the contract gives.
    """
    if not _state_fits(transition, state):
        wanted = (
            "a new subject" if transition.creates else " or ".join(transition.from_states)
        )
        return StateDiffers(f"state is {state!r}, needs {wanted}")
    if actor.kind in transition.actors:
        return Allowed()
    if human_only(transition.actors):
        return NeedsHuman(f"{transition.name!r} needs a human decision")
    kinds = " or ".join(sorted(kind.value for kind in transition.actors)) or "no actor"
    return NotForActor(f"{transition.name!r} is for {kinds}, not {actor.kind.value}")


def judge(
    machine: Machine, state: str | None, transition: Transition, actor: Actor
) -> Verdict:
    """R1: allow only if the state fits the transition and the actor kind may.

    ``transition`` is one of ``machine``'s; finding it by name is ``Machine.find``'s
    job, so a name that the machine lacks never reaches a verdict. A transition
    that is not ``machine``'s is a caller's bug and raises ``ValueError``.
    """
    if machine.find(transition.name) != transition:
        raise ValueError(f"{transition.name!r} is not a transition of this machine")
    return _verdict(transition, state, actor)


def allowed(
    machine: Machine, state: str | None, actor: Actor, include_unreachable: bool = False
) -> tuple[AllowedTransition, ...]:
    """R3: the transitions out of ``state``, each with its verdict for ``actor``.

    Transitions whose from-states do not include ``state`` are left out unless
    ``include_unreachable`` is set (then they carry ``StateDiffers``).
    """
    result: list[AllowedTransition] = []
    for transition in machine.transitions:
        verdict = _verdict(transition, state, actor)
        if isinstance(verdict, StateDiffers) and not include_unreachable:
            continue
        result.append(AllowedTransition(transition, verdict))
    return tuple(result)


def next_steps(
    machine: Machine,
    state: str | None,
    actor: Actor,
    subject: str | None,
) -> tuple[NextStep, ...]:
    """R10: next steps derived from the state by R3, never written per command.

    ``subject`` is the subject the steps are for (``None`` when they create
    one); each step carries it, and its verdict for ``actor``. A transition
    the state does not fit is not a step.
    """
    steps: list[NextStep] = []
    for entry in allowed(machine, state, actor):
        transition = entry.transition
        match entry.verdict:
            case StateDiffers():
                continue
            case Allowed() | NeedsHuman() | NotForActor() as verdict:
                steps.append(
                    NextStep(
                        transition=transition.name,
                        subject=subject,
                        actors=tuple(sorted(transition.actors, key=lambda k: k.value)),
                        effect=f"{state or 'none'} -> {transition.to_state}",
                        verdict=verdict,
                    )
                )
    return tuple(steps)
