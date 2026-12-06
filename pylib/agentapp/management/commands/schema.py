"""schema: the JSON Schema of the envelope, and each command's arguments.

The envelope schema is not written by hand. It is inferred from what
``to_wire`` produces for sample Outcomes (``schema_samples``): each kind of
result, an ok run that created a subject (so ``state.from`` may be null), and
every field set away from its default at least once. A key present in all
samples is required, the types seen are the types allowed, and the status enum
comes from ``Status``. Adding a field to ``Outcome`` or to a result (and so to
the envelope) therefore shows up here without a change.
The only fixed choices are that ``data`` is any object and that ``status`` is one
of the ``Status`` values.

The samples go through a sample command (``sample_specs``) and a sample
launch, so that every form a step can take (a slot, a subject word, a positional
and an option param, a hand-off line) is in the schema.

The schema uses only ``type``, ``required``, ``properties``, ``enum`` and
``items``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.outcome import (
    AppliedRun,
    Done,
    ErrorInfo,
    FailedRun,
    NextStep,
    OkRun,
    Outcome,
    RefusedRun,
    StateChange,
    Status,
    UnusableRun,
)
from agentapp.domain.machine import Transition
from agentapp.domain.plain import plain
from agentapp.domain.record import Record
from agentapp.domain.refusal import NeedsHuman
from agentapp.management.base import BaseCommand, SubjectArg
from agentapp.management.builtin import BuiltinContext, Plan
from agentapp.management.commands import builtin_specs
from agentapp.management.contract import Launch
from agentapp.management.envelope import envelope, to_wire
from agentapp.management.registry import ArgumentSpec, CommandSpec, MovesBy, TiedTo, subject_dest

JSON_SCHEMA = "https://json-schema.org/draft/2020-12/schema"


def schema_samples() -> tuple[Outcome, ...]:
    """Sample Outcomes: each kind of result, and each field away from its default once.

    An ok run bare and one with text and data; a run that applied a transition
    and created a subject (``from`` is null), and one with text, data, a state
    change, next steps (one with a hand-off) and a record; then a refused run
    with ``dont`` entries, a failed run with its own returncode, data and text,
    and an unusable run. A test holds that every kind and every field stays
    covered, which is what lets a field added to a result reach the schema
    without a change here.
    """
    open_step = NextStep("t", "s", (ActorKind.AI,), "a -> b")
    gated = NextStep(
        "t", None, (ActorKind.HUMAN,), "a -> b", NeedsHuman("'t' needs a human decision")
    )
    return (
        Outcome("c", "ai:a", OkRun("", {})),
        Outcome("c", "ai:a", OkRun("text", {"k": 1})),
        Outcome("c", "ai:a", AppliedRun("", {}, StateChange("s", None, "b"))),
        Outcome(
            "c", "ai:a", AppliedRun("text", {"k": 1}, StateChange("s", "a", "b")),
            (open_step, gated), 1,
        ),
        Outcome("c", "ai:a", RefusedRun(ErrorInfo("what", "why", "fix", ("dont",)))),
        Outcome("c", "ai:a", FailedRun(ErrorInfo("what", "why", "fix"), 3, {"k": 1}, "text")),
        Outcome("c", "ai:a", UnusableRun(ErrorInfo("what", "why", "fix"))),
    )


def sample_specs() -> Mapping[str, CommandSpec]:
    """A command for the sample steps: a subject, a required option, and two optional ones."""
    arguments = (
        ArgumentSpec("plan_id", (), True, "the plan", True, None),
        ArgumentSpec("reason", ("--reason",), True, "why", True, None),
        ArgumentSpec("mode", ("--mode",), False, "how", True, ("fast", "slow")),
        ArgumentSpec("force", ("--force",), False, "skip checks", False, None),
    )
    transition = Transition("t", ("a",), "b", frozenset({ActorKind.AI}))
    role = TiedTo(transition, MovesBy(SubjectArg("plan_id")))
    return {"c": CommandSpec("c", "a sample", arguments, role)}


def sample_launch() -> Launch:
    return Launch(Path("/sample/manage.py"), Path("/sample"))


def _samples() -> list[dict[str, Any]]:
    specs, launch = sample_specs(), sample_launch()
    return [to_wire(envelope(o, specs, launch)) for o in schema_samples()]


def _type_of(value: Any) -> str:
    if value is None:
        return "null"
    for kind, name in ((bool, "boolean"), (int, "integer"), (float, "number"),
                       (str, "string"), (list, "array"), (dict, "object")):
        if isinstance(value, kind):
            return name
    raise TypeError(f"no JSON type for {type(value).__name__}")


def infer(values: list[Any]) -> dict[str, Any]:
    """The schema that fits every value in ``values`` (type, properties, required, items)."""
    types = sorted({_type_of(v) for v in values}, key=_type_of_order)
    schema: dict[str, Any] = {"type": types[0] if len(types) == 1 else types}
    objects = [v for v in values if isinstance(v, dict)]
    if objects:
        keys = sorted({k for o in objects for k in o})
        schema["properties"] = {k: infer([o[k] for o in objects if k in o]) for k in keys}
        schema["required"] = [k for k in keys if all(k in o for o in objects)]
    items = [i for v in values if isinstance(v, list) for i in v]
    if items:
        schema["items"] = infer(items)
    return schema


def _type_of_order(name: str) -> tuple[int, str]:
    return (name == "null", name)  # "null" last: ["object", "null"]


def envelope_schema() -> dict[str, Any]:
    """The JSON Schema of the one object a run prints."""
    schema = infer(_samples())
    schema["$schema"] = JSON_SCHEMA
    schema["title"] = "agentapp envelope"
    schema["properties"]["status"] = {"type": "string", "enum": [s.value for s in Status]}
    schema["properties"]["data"] = {"type": "object"}
    return schema


# The wire: what ``schema`` prints as its data. The envelope schema is inferred
# (above), so it is passed through as it is; the rest is a DTO and one mapper.

@dataclass(frozen=True)
class ArgumentWire:
    name: str
    flags: tuple[str, ...]
    required: bool
    help: str


@dataclass(frozen=True)
class ArgumentsWire:
    help: str
    transition: str | None
    subject_argument: str | None
    arguments: tuple[ArgumentWire, ...]


def _arguments_wire(spec: CommandSpec) -> ArgumentsWire:
    return ArgumentsWire(
        spec.help,
        spec.transition,
        subject_dest(spec),
        tuple(ArgumentWire(a.dest, a.flags, a.required, a.help) for a in spec.arguments),
    )


@dataclass(frozen=True)
class SchemaWire:
    envelope: dict[str, Any]
    commands: dict[str, ArgumentsWire]
    builtins: dict[str, ArgumentsWire]


def _schema_wire(
    envelope: dict[str, Any], commands: Mapping[str, CommandSpec], builtins: Mapping[str, CommandSpec]
) -> SchemaWire:
    return SchemaWire(
        envelope,
        {name: _arguments_wire(spec) for name, spec in commands.items()},
        {name: _arguments_wire(spec) for name, spec in builtins.items()},
    )


class Command(BaseCommand):
    help = "Show the JSON Schema of the envelope and the arguments of each command."

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        def execute(actor: Actor, records: tuple[Record, ...]) -> Done:
            commands = dict(sorted(ctx.specs.items()))
            builtins = builtin_specs()
            wire = _schema_wire(envelope_schema(), commands, builtins)
            text = f"envelope schema; {len(commands)} app commands, {len(builtins)} built-in"
            return Done(text, plain(wire))

        return Plan(execute)
