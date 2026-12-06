"""Machine: states and transitions, folding state from records, and judging."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from agentapp.domain.actor import Actor, ActorKind, human_only
from agentapp.domain.outcome import NextStep
from agentapp.domain.record import Fields, Record, Scalar, applied
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor, StateDiffers, Verdict


@dataclass(frozen=True)
class Transition:
    """``from_states`` empty means the transition creates a new subject.

    ``keeps`` names the values the transition's record keeps: the dests of the
    arguments of every command tied to it. What is kept is the parsed input, so
    a reader sees what was asked for.
    """

    name: str
    from_states: tuple[str, ...]
    to_state: str
    actors: frozenset[ActorKind]
    keeps: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.keeps, str):  # tuple("title") would keep 't', 'i', 't', 'l', 'e'
            raise TypeError(f"keeps of {self.name!r} must be a tuple of names, such as ({self.keeps!r},)")
        # A list would leave the transition unhashable and unequal to the same
        # transition built with a tuple, so it is held as a tuple.
        object.__setattr__(self, "keeps", tuple(self.keeps))
        if not all(isinstance(kept, str) for kept in self.keeps):
            raise TypeError(f"keeps of {self.name!r} must name its values with str, got {self.keeps!r}")
        if len(set(self.keeps)) != len(self.keeps):
            raise ValueError(f"keeps of {self.name!r} names a value twice: {self.keeps!r}")

    @property
    def creates(self) -> bool:
        return not self.from_states

    @property
    def human_only(self) -> bool:
        """Only a person may take it: the decision the record must show was a human's."""
        return human_only(self.actors)


@dataclass(frozen=True)
class Numbered:
    """A new subject that is given no id gets ``<prefix>-<n>``, decided by ``subject_id.next_id``."""

    prefix: str

    def __post_init__(self) -> None:
        # An empty prefix would number subjects '-1', '-2', ...
        if not isinstance(self.prefix, str) or not self.prefix:
            raise ValueError(f"Numbered needs a non-empty prefix, such as Numbered('P'), got {self.prefix!r}")


@dataclass(frozen=True)
class GivenIds:
    """The framework never gives a new subject an id: the caller always gives it."""


@dataclass(frozen=True)
class Machine:
    """``ids`` says how a creating run that is given no id gets one."""

    states: tuple[str, ...]
    transitions: tuple[Transition, ...]
    ids: Numbered | GivenIds = GivenIds()

    def __post_init__(self) -> None:
        # Anything else (a bare prefix string, say) would reach discovery's match
        # on ids and fail there as a command that cannot build its arguments.
        if not isinstance(self.ids, (Numbered, GivenIds)):
            raise TypeError(f"a machine's ids must be Numbered(<prefix>) or GivenIds(), got {self.ids!r}")
        # find returns the first of a name, so a second one (with other keeps,
        # say) would be read by nothing.
        names = [t.name for t in self.transitions]
        twice = sorted({name for name in names if names.count(name) > 1})
        if twice:
            raise ValueError(f"a machine names each transition once; named twice: {twice!r}")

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


@dataclass(frozen=True)
class Step:
    """A TransitionRef without the subject, stacked inside a subject."""

    transition: str
    from_state: str | None
    to_state: str
    fields: Fields


@dataclass(frozen=True)
class AtSubject:
    """The subject a run acts on, and its state.

    ``subject`` is the subject the run acts on, and ``state`` its state folded
    from the ledger before the command ran (``None`` while it has none). A run
    that does not apply a transition leaves it as it was, so for such a run it
    is also the state after.
    """

    subject: str
    state: str | None


@dataclass(frozen=True)
class NoSubject:
    """The run acts on no subject: a command with no transition, a run that was
    not resolved, or a creating run that was refused or failed."""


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

    Only applied transitions are read (``applied``). Each one adds a ``Step`` to
    its subject, in order; a subject's state is the ``to_state`` of its last
    step. This is the one place records are folded into subjects.
    """
    stacked: dict[str, list[Step]] = {}
    for step in applied(records):
        ref = step.ref
        stacked.setdefault(ref.subject, []).append(
            Step(ref.transition, ref.from_state, ref.to_state, ref.fields)
        )
    return tuple(
        Subject(subject, steps[-1].to_state, tuple(steps)) for subject, steps in stacked.items()
    )


def fold(records: Iterable[Record], subject: str) -> str | None:
    """The subject's state, derived from the records; ``None`` if it has none."""
    return next((s.state for s in project(records) if s.id == subject), None)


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


def judge(state: str | None, transition: Transition, actor: Actor) -> Verdict:
    """R1: allow only if the state fits the transition and the actor kind may.

    ``transition`` is a value already found in the machine: finding it by name
    is ``Machine.find``'s job, done once, by discovery, which resolves every
    command of a run, so a name the machine lacks never reaches a verdict.
    """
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
