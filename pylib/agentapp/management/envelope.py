"""The envelope: the one object a run prints, and the one place its form is decided.

The domain hands over an ``Outcome`` made of domain values. Here it becomes
what leaves the process: each next step gets the command that takes it (from
``contract``) and, for a step that needs a human, the line to hand to them. The
envelope and its steps are plain values first (``Envelope``, ``StepView``), so
a caller that needs the steps (``status``) and the printer (``dumps``) read the
same thing, and only ``step_wire`` and ``to_wire`` know the JSON keys.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping

from agentapp.domain.outcome import ErrorInfo, NextStep, Outcome, StateChange, Status
from agentapp.management.contract import (
    Launch,
    Literal,
    OptionParam,
    Param,
    Positional,
    Slot,
    SubjectWord,
    Word,
    command_line,
    hand_off,
)
from agentapp.management.registry import CommandSpec, commands_for


@dataclass(frozen=True)
class StepView:
    """A next step as it leaves the process.

    ``argv`` is the command name and the words it needs; ``params`` are all the
    arguments it accepts. ``hand_off`` is set only for a step that needs a human
    and only when the app knows where it was started.
    """

    command: str
    transition: str
    actor: str
    allowed: bool
    effect: str
    argv: tuple[Word, ...]
    params: tuple[Param, ...]
    needs_human: bool
    hand_off: str | None


@dataclass(frozen=True)
class Envelope:
    status: Status
    command: str
    actor: str
    text: str
    data: Mapping[str, Any]
    state: StateChange | None
    next: tuple[StepView, ...]
    error: ErrorInfo | None
    record: int | None


def _actor(step: NextStep) -> str:
    kinds = sorted(kind.value for kind in step.actors)
    return kinds[0] if len(kinds) == 1 else "any"


def step_view(
    step: NextStep, specs: Mapping[str, CommandSpec], launch: Launch | None
) -> StepView:
    """The step with its command: what to run, what to fill in, and for a human, the line."""
    line = command_line(step.transition, step.subject, specs)
    # No command takes the transition: there is no line a person could run.
    runnable = bool(commands_for(step.transition, specs))
    handed = (
        hand_off(line, launch) if step.needs_human and launch is not None and runnable else None
    )
    return StepView(
        command=line.command,
        transition=step.transition,
        actor=_actor(step),
        allowed=step.allowed,
        effect=step.effect,
        argv=(Literal(line.name), *line.words),
        params=line.params,
        needs_human=step.needs_human,
        hand_off=handed,
    )


def envelope(
    outcome: Outcome, specs: Mapping[str, CommandSpec], launch: Launch | None
) -> Envelope:
    return Envelope(
        status=outcome.status,
        command=outcome.command,
        actor=outcome.actor,
        text=outcome.text,
        data=outcome.data,
        state=outcome.state,
        next=tuple(step_view(step, specs, launch) for step in outcome.next),
        error=outcome.error,
        record=outcome.record,
    )


def _word_wire(word: Word) -> str | dict[str, str]:
    if isinstance(word, Slot):
        return {"slot": word.param}
    return word.value if isinstance(word, SubjectWord) else word.text


def _param_wire(param: Param) -> dict[str, Any]:
    choices = None if param.choices is None else list(param.choices)
    if isinstance(param, Positional):
        return {
            "kind": "positional", "name": param.name, "required": param.required,
            "help": param.help, "choices": choices,
        }
    assert isinstance(param, OptionParam)
    return {
        "kind": "option", "name": param.name, "flag": param.flag,
        "required": param.required, "takes_value": param.takes_value,
        "help": param.help, "choices": choices,
    }


def step_wire(view: StepView) -> dict[str, Any]:
    """A step as JSON: the keys a caller has always read, and ``argv`` and ``params``.

    ``needs`` is present only when a human is needed, and ``hand_off`` only when
    there is a line to hand over.
    """
    out: dict[str, Any] = {
        "command": view.command,
        "transition": view.transition,
        "actor": view.actor,
        "allowed": view.allowed,
        "effect": view.effect,
        "argv": [_word_wire(w) for w in view.argv],
        "params": [_param_wire(p) for p in view.params],
    }
    if view.needs_human:
        out["needs"] = "human"
    if view.hand_off is not None:
        out["hand_off"] = view.hand_off
    return out


def to_wire(env: Envelope) -> dict[str, Any]:
    return {
        "status": env.status.value,
        "command": env.command,
        "actor": env.actor,
        "text": env.text,
        "data": dict(env.data),
        "state": env.state.to_dict() if env.state else None,
        "next": [step_wire(view) for view in env.next],
        "error": env.error.to_dict() if env.error else None,
        "record": env.record,
    }


def dumps(env: Envelope) -> str:
    """R9: the envelope as one deterministic JSON object."""
    return json.dumps(
        to_wire(env), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )
