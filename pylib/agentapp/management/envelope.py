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
from typing import Any, Iterable, Mapping

from agentapp.domain.outcome import ErrorInfo, NextStep, Outcome, StateChange, Status
from agentapp.management.contract import (
    AppContract,
    CommandLine,
    HandOff,
    HumanOnly,
    Launch,
    Literal,
    NoCommand,
    NoLaunch,
    OptionParam,
    Param,
    PersonLine,
    Positional,
    Slot,
    SubjectWord,
    Who,
    Word,
    command_line,
    hand_off_for,
)
from agentapp.management.registry import CommandSpec


@dataclass(frozen=True)
class StepView:
    """A next step as it leaves the process.

    ``argv`` is the command name and the words it needs; ``params`` are all the
    arguments it accepts. ``who`` says who may take the step and, for a person's
    step, whether a line can be handed over; it goes on the wire as ``hand_off``
    only for a step that needs a human now (``step_wire``).
    """

    command: str
    transition: str
    actor: str
    allowed: bool
    effect: str
    argv: tuple[Word, ...]
    params: tuple[Param, ...]
    needs_human: bool
    who: Who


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
    who = hand_off_for(step.actors, line, specs, launch, step.transition)
    return StepView(
        command=line.command,
        transition=step.transition,
        actor=_actor(step),
        allowed=step.allowed,
        effect=step.effect,
        argv=(Literal(line.name), *line.words),
        params=line.params,
        needs_human=step.needs_human,
        who=who,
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
        # A step the running actor may take itself has no line to hand over.
        if isinstance(view.who, HumanOnly) and isinstance(view.who.hand_off, PersonLine):
            out["hand_off"] = view.who.hand_off.text
    return out


def _hand_off_wire(handed: HandOff) -> dict[str, Any]:
    if isinstance(handed, PersonLine):
        return {"kind": "person_line", "text": handed.text}
    if isinstance(handed, NoLaunch):
        return {"kind": "no_launch"}
    assert isinstance(handed, NoCommand)
    return {"kind": "no_command"}


def _who_wire(who: Who) -> dict[str, Any]:
    if not isinstance(who, HumanOnly):
        return {"kind": "open", "actors": sorted(kind.value for kind in who.actors)}
    return {"kind": "human_only", "hand_off": _hand_off_wire(who.hand_off)}


def hook_rules_data(
    env_var: str,
    entry: str | None,
    human_prefix: str,
    claiming: str,
    commands: Iterable[tuple[str, str]],
) -> dict[str, Any]:
    """The rules of the emitted hook as JSON, in the form the hook script reads them.

    ``entry`` is the entry script's file name, ``None`` when it is not known;
    ``human_prefix`` is how a person's actor value starts and ``claiming`` the
    reason to print when a caller claims to be one; ``commands`` are the
    commands only a person may run, each with the reason to print for it.
    """
    return {
        "env_var": env_var,
        "entry": entry,
        "human_prefix": human_prefix,
        "claiming": claiming,
        "commands": [{"command": name, "reason": reason} for name, reason in commands],
    }


def _line_wire(line: CommandLine) -> dict[str, Any]:
    """The words and the params of a command line, as a step has them."""
    return {
        "argv": [_word_wire(Literal(line.name)), *(_word_wire(w) for w in line.words)],
        "params": [_param_wire(p) for p in line.params],
    }


def contract_data(contract: AppContract) -> dict[str, Any]:
    """An app's contract as JSON: what ``guide`` prints as its data."""
    return {
        "package": contract.package,
        "summary": contract.summary,
        "states": list(contract.states),
        "transitions": [
            {
                "transition": t.name,
                "from": list(t.from_states),
                "to": t.to_state,
                **_line_wire(t.line),
                "taken_by": list(t.taken_by),
                "who": _who_wire(t.who),
            }
            for t in contract.transitions
        ],
        "others": [
            {"name": o.name, "help": o.help, **_line_wire(o.line)} for o in contract.others
        ],
        "actor": {
            "env_var": contract.actor.env_var,
            "ai_form": contract.actor.ai_form,
            "human_form": contract.actor.human_form,
        },
        "launch": (
            None if contract.launch is None
            else {"entry": str(contract.launch.entry), "root": str(contract.launch.root)}
        ),
    }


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
