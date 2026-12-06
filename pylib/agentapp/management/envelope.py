"""The envelope: the one object a run prints, and the one place its form is decided.

The domain hands over an ``Outcome`` made of domain values. Here it becomes
what leaves the process: each next step gets the command that takes it (from
``contract``) and, for a step that needs a human, the line to hand to them. The
envelope and its steps are plain values first (``Envelope``, ``StepView``), so
a caller that needs the steps (``status``) and the printer (``dumps``) read the
same thing.

The JSON form is the wire DTOs below: one frozen dataclass per form, and one
mapper (``_<form>_wire``) from the value it shows to the DTO. A tagged form is
one DTO per variant, whose tag is an ``init=False`` field; a key that is present
only sometimes is a variant of its own, not an omitted key. ``plain``
(``agentapp/domain/plain.py``) is the only code that turns one of the
framework's wire DTOs into a dict (an app's own commands are user code and
use ``dataclasses.asdict``).
The domain's names are never the wire's keys: ``ErrorInfo``, ``StateChange``
and ``ActorRule`` are each mapped to a DTO of their own.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, assert_never

from agentapp.domain.outcome import (
    ErrorInfo,
    FailedRun,
    NextStep,
    OkRun,
    Outcome,
    RefusedRun,
    RunResult,
    StateChange,
    UnusableRun,
)
from agentapp.domain.plain import WIRE, plain
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor
from agentapp.management.contract import (
    ActorRule,
    AppContract,
    CommandLine,
    HandOff,
    HumanOnly,
    Launch,
    Literal,
    NoCommand,
    NoLaunch,
    Open,
    OptionParam,
    OtherCommand,
    Param,
    PersonLine,
    Positional,
    Slot,
    SubjectWord,
    TransitionEntry,
    Who,
    Word,
    command_line,
    hand_off_line,
)
from agentapp.management.registry import CommandSpec


@dataclass(frozen=True)
class MayTake:
    """The running actor may take the step."""


@dataclass(frozen=True)
class HumanStep:
    """Only a person may take it, and the running actor is not one.

    ``hand_off`` says whether a line can be handed to a person.
    """

    hand_off: HandOff


@dataclass(frozen=True)
class OtherActorStep:
    """The step is for another kind of actor than the running one."""


StepAccess = MayTake | HumanStep | OtherActorStep


@dataclass(frozen=True)
class StepView:
    """A next step as it leaves the process.

    ``argv`` is the command name and the words it needs; ``params`` are all the
    arguments it accepts. ``access`` says how the step looks to the running
    actor; the hand-off line goes on the wire only for a ``HumanStep``
    (``_step_wire``).
    """

    command: str
    transition: str
    actor: str
    effect: str
    argv: tuple[Word, ...]
    params: tuple[Param, ...]
    access: StepAccess


@dataclass(frozen=True)
class Envelope:
    """An Outcome with each next step as a view. ``result`` is the run's own."""

    command: str
    actor: str
    result: RunResult
    next: tuple[StepView, ...]
    record: int | None


def _actor(step: NextStep) -> str:
    kinds = sorted(kind.value for kind in step.actors)
    return kinds[0] if len(kinds) == 1 else "any"


def _access(
    step: NextStep, line: CommandLine, specs: Mapping[str, CommandSpec], launch: Launch | None
) -> StepAccess:
    match step.verdict:
        case Allowed():
            return MayTake()
        case NeedsHuman():
            return HumanStep(hand_off_line(line, specs, launch, step.transition))
        case NotForActor():
            return OtherActorStep()
        case unknown:
            assert_never(unknown)


def step_view(
    step: NextStep, specs: Mapping[str, CommandSpec], launch: Launch | None
) -> StepView:
    """The step with its command: what to run, what to fill in, and for a human, the line."""
    line = command_line(step.transition, step.subject, specs)
    return StepView(
        command=line.command,
        transition=step.transition,
        actor=_actor(step),
        effect=step.effect,
        argv=(Literal(line.name), *line.words),
        params=line.params,
        access=_access(step, line, specs, launch),
    )


def envelope(
    outcome: Outcome, specs: Mapping[str, CommandSpec], launch: Launch | None
) -> Envelope:
    return Envelope(
        command=outcome.command,
        actor=outcome.actor,
        result=outcome.result,
        next=tuple(step_view(step, specs, launch) for step in outcome.next),
        record=outcome.record,
    )


# The wire: words and params.

@dataclass(frozen=True)
class SlotWire:
    slot: str


# A word the caller types as it is is a string; one it must supply is a slot.
WordWire = str | SlotWire


def _word_wire(word: Word) -> WordWire:
    match word:
        case Literal(text=text):
            return text
        case SubjectWord(value=value):
            return value
        case Slot(param=param):
            return SlotWire(param)
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class PositionalWire:
    name: str
    required: bool
    help: str
    choices: tuple[str, ...] | None
    kind: str = field(default="positional", init=False)


@dataclass(frozen=True)
class OptionWire:
    name: str
    flag: str
    required: bool
    takes_value: bool
    help: str
    choices: tuple[str, ...] | None
    kind: str = field(default="option", init=False)


ParamWire = PositionalWire | OptionWire


def _param_wire(param: Param) -> ParamWire:
    match param:
        case Positional():
            return PositionalWire(param.name, param.required, param.help, param.choices)
        case OptionParam():
            return OptionWire(
                param.name, param.flag, param.required, param.takes_value, param.help,
                param.choices,
            )
        case unknown:
            assert_never(unknown)


def _argv_wire(words: Iterable[Word]) -> tuple[WordWire, ...]:
    return tuple(_word_wire(w) for w in words)


def _params_wire(params: Iterable[Param]) -> tuple[ParamWire, ...]:
    return tuple(_param_wire(p) for p in params)


# The wire: a next step. Which variant a step is decided in ``_step_wire`` only.

@dataclass(frozen=True)
class StepWire:
    """A step the running actor may take (``allowed``), or one for another kind of actor."""

    command: str
    transition: str
    actor: str
    allowed: bool
    effect: str
    argv: tuple[WordWire, ...]
    params: tuple[ParamWire, ...]


@dataclass(frozen=True)
class HumanStepWire:
    """A step only a person may take, with no line to hand over."""

    command: str
    transition: str
    actor: str
    effect: str
    argv: tuple[WordWire, ...]
    params: tuple[ParamWire, ...]
    allowed: bool = field(default=False, init=False)
    needs: str = field(default="human", init=False)


@dataclass(frozen=True)
class HandOffStepWire:
    """A step only a person may take, with the line to hand them."""

    command: str
    transition: str
    actor: str
    effect: str
    argv: tuple[WordWire, ...]
    params: tuple[ParamWire, ...]
    hand_off: str
    allowed: bool = field(default=False, init=False)
    needs: str = field(default="human", init=False)


AnyStepWire = StepWire | HumanStepWire | HandOffStepWire


def _step_wire(view: StepView) -> AnyStepWire:
    """``needs`` is on the wire only when a human is needed, and ``hand_off`` only
    when there is a line to hand over: each is a variant of its own."""
    argv, params = _argv_wire(view.argv), _params_wire(view.params)
    match view.access:
        case MayTake():
            return StepWire(
                view.command, view.transition, view.actor, True, view.effect, argv, params
            )
        case OtherActorStep():
            return StepWire(
                view.command, view.transition, view.actor, False, view.effect, argv, params
            )
        case HumanStep(hand_off=PersonLine(text=line)):
            return HandOffStepWire(
                view.command, view.transition, view.actor, view.effect, argv, params, line
            )
        case HumanStep():
            return HumanStepWire(
                view.command, view.transition, view.actor, view.effect, argv, params
            )
        case unknown:
            assert_never(unknown)


def step_wire(view: StepView) -> dict[str, Any]:
    """A step as JSON: the keys a caller has always read, and ``argv`` and ``params``."""
    return plain(_step_wire(view))  # type: ignore[no-any-return]


# The wire: what status prints as its data.

@dataclass(frozen=True)
class SubjectStatusWire:
    subject: str
    state: str | None
    next: tuple[AnyStepWire, ...]


@dataclass(frozen=True)
class StatusWire:
    subjects: tuple[SubjectStatusWire, ...]
    new: tuple[AnyStepWire, ...]


def _status_wire(
    subjects: Iterable[tuple[str, str | None, Iterable[StepView]]], new: Iterable[StepView]
) -> StatusWire:
    return StatusWire(
        tuple(
            SubjectStatusWire(subject, state, tuple(_step_wire(v) for v in views))
            for subject, state, views in subjects
        ),
        tuple(_step_wire(v) for v in new),
    )


def status_data(
    subjects: Iterable[tuple[str, str | None, Iterable[StepView]]], new: Iterable[StepView]
) -> dict[str, Any]:
    """What ``status`` prints as its data: each subject with its state and steps, and
    the steps that make a new subject."""
    return plain(_status_wire(subjects, new))  # type: ignore[no-any-return]


# The wire: an app's contract, as ``guide`` prints it.

@dataclass(frozen=True)
class PersonLineWire:
    text: str
    kind: str = field(default="person_line", init=False)


@dataclass(frozen=True)
class NoLaunchWire:
    kind: str = field(default="no_launch", init=False)


@dataclass(frozen=True)
class NoCommandWire:
    kind: str = field(default="no_command", init=False)


HandOffWire = PersonLineWire | NoLaunchWire | NoCommandWire


def _hand_off_wire(handed: HandOff) -> HandOffWire:
    match handed:
        case PersonLine(text=text):
            return PersonLineWire(text)
        case NoLaunch():
            return NoLaunchWire()
        case NoCommand():
            return NoCommandWire()
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class OpenWire:
    actors: tuple[str, ...]
    kind: str = field(default="open", init=False)


@dataclass(frozen=True)
class HumanOnlyWire:
    hand_off: HandOffWire
    kind: str = field(default="human_only", init=False)


WhoWire = OpenWire | HumanOnlyWire


def _who_wire(who: Who) -> WhoWire:
    match who:
        case Open(actors=actors):
            return OpenWire(tuple(sorted(kind.value for kind in actors)))
        case HumanOnly(hand_off=handed):
            return HumanOnlyWire(_hand_off_wire(handed))
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class TransitionWire:
    name: str = field(metadata={WIRE: "transition"})
    from_states: tuple[str, ...] = field(metadata={WIRE: "from"})
    to_state: str = field(metadata={WIRE: "to"})
    argv: tuple[WordWire, ...]
    params: tuple[ParamWire, ...]
    taken_by: tuple[str, ...]
    who: WhoWire


def _transition_wire(entry: TransitionEntry) -> TransitionWire:
    return TransitionWire(
        entry.name,
        entry.from_states,
        entry.to_state,
        _argv_wire((Literal(entry.line.name), *entry.line.words)),
        _params_wire(entry.line.params),
        entry.taken_by,
        _who_wire(entry.who),
    )


@dataclass(frozen=True)
class OtherWire:
    name: str
    help: str
    argv: tuple[WordWire, ...]
    params: tuple[ParamWire, ...]


def _other_wire(other: OtherCommand) -> OtherWire:
    return OtherWire(
        other.name,
        other.help,
        _argv_wire((Literal(other.line.name), *other.line.words)),
        _params_wire(other.line.params),
    )


@dataclass(frozen=True)
class ActorRuleWire:
    env_var: str
    ai_form: str
    human_form: str


def _actor_rule_wire(rule: ActorRule) -> ActorRuleWire:
    return ActorRuleWire(rule.env_var, rule.ai_form, rule.human_form)


@dataclass(frozen=True)
class LaunchWire:
    entry: str
    root: str


def _launch_wire(launch: Launch | None) -> LaunchWire | None:
    return None if launch is None else LaunchWire(str(launch.entry), str(launch.root))


@dataclass(frozen=True)
class ContractWire:
    package: str
    summary: str
    states: tuple[str, ...]
    transitions: tuple[TransitionWire, ...]
    others: tuple[OtherWire, ...]
    actor: ActorRuleWire
    launch: LaunchWire | None


def _contract_wire(contract: AppContract) -> ContractWire:
    return ContractWire(
        contract.package,
        contract.summary,
        contract.states,
        tuple(_transition_wire(t) for t in contract.transitions),
        tuple(_other_wire(o) for o in contract.others),
        _actor_rule_wire(contract.actor),
        _launch_wire(contract.launch),
    )


def contract_data(contract: AppContract) -> dict[str, Any]:
    """An app's contract as JSON: what ``guide`` prints as its data."""
    return plain(_contract_wire(contract))  # type: ignore[no-any-return]


# The wire: the envelope itself.

@dataclass(frozen=True)
class StateWire:
    subject: str
    from_state: str | None = field(metadata={WIRE: "from"})
    to_state: str = field(metadata={WIRE: "to"})


def _state_wire(change: StateChange) -> StateWire:
    return StateWire(change.subject, change.from_state, change.to_state)


@dataclass(frozen=True)
class ErrorWire:
    what: str
    why: str
    fix: str
    dont: tuple[str, ...]


def _error_wire(error: ErrorInfo) -> ErrorWire:
    return ErrorWire(error.what, error.why, error.fix, error.dont)


@dataclass(frozen=True)
class EnvelopeWire:
    status: str
    command: str
    actor: str
    text: str
    # The command's own data. ``plain`` still walks it: tuples become lists, a
    # dict subclass a dict, and a dataclass in it a dict like any DTO.
    data: dict[str, Any]
    state: StateWire | None
    next: tuple[AnyStepWire, ...]
    error: ErrorWire | None
    record: int | None


def _result_wire(
    result: RunResult,
) -> tuple[str, Mapping[str, Any], StateWire | None, ErrorWire | None]:
    """The text, data, state change and error every envelope has, from the result.

    A kind of result that has no such field writes its empty value (``""``,
    ``{}``, ``null``), so the envelope keeps one form whatever the result.
    """
    match result:
        case OkRun(text=text, data=data, state=state):
            return text, data, None if state is None else _state_wire(state), None
        case FailedRun(error=error, data=data, text=text):
            return text, data, None, _error_wire(error)
        case RefusedRun(error=error) | UnusableRun(error=error):
            return "", {}, None, _error_wire(error)
        case unknown:
            assert_never(unknown)


def _envelope_wire(env: Envelope) -> EnvelopeWire:
    text, data, state, error = _result_wire(env.result)
    return EnvelopeWire(
        env.result.STATUS.value,
        env.command,
        env.actor,
        text,
        dict(data),
        state,
        tuple(_step_wire(view) for view in env.next),
        error,
        env.record,
    )


def to_wire(env: Envelope) -> dict[str, Any]:
    return plain(_envelope_wire(env))  # type: ignore[no-any-return]


def dumps(env: Envelope) -> str:
    """R9: the envelope as one deterministic JSON object."""
    return json.dumps(
        to_wire(env), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )
