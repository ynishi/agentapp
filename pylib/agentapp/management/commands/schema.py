"""schema: the JSON Schema of the envelope, and each command's arguments.

The envelope schema is not written by hand. It is inferred from what
``to_wire`` produces for sample Outcomes: one bare, one that created a
subject (so ``state.from`` may be null), and one with every field set away from
its default: a key present in all samples is required, the types seen are the
types allowed, and the status enum comes from ``Status``. Adding a field to
``Outcome`` (and so to the envelope) therefore shows up here without a change.
The only fixed choices are that ``data`` is any object and that ``status`` is one
of the ``Status`` values.

The full sample goes through a sample command (``sample_specs``) and a sample
launch, so that every form a step can take (a slot, a subject word, a positional
and an option param, a hand-off line) is in the schema.

The schema uses only ``type``, ``required``, ``properties``, ``enum`` and
``items``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.outcome import (
    ErrorInfo,
    NextStep,
    Outcome,
    StateChange,
    Status,
)
from agentapp.domain.record import Record
from agentapp.domain.refusal import NeedsHuman
from agentapp.management.base import BaseCommand
from agentapp.management.builtin import BuiltinContext, Plan
from agentapp.management.commands import builtin_specs
from agentapp.management.contract import Launch
from agentapp.management.envelope import envelope, to_wire
from agentapp.management.registry import ArgumentSpec, CommandSpec

JSON_SCHEMA = "https://json-schema.org/draft/2020-12/schema"


def full_sample() -> Outcome:
    """An Outcome with every field set to a value other than its default.

    A test holds that this stays so, which is what lets a field added to
    ``Outcome`` reach the schema without a change here.
    """
    plain = NextStep("t", "s", (ActorKind.AI,), "a -> b")
    gated = NextStep(
        "t", None, (ActorKind.HUMAN,), "a -> b", NeedsHuman("'t' needs a human decision")
    )
    return Outcome(
        Status.REFUSED, "c", "ai:a", "text", {"k": 1}, StateChange("s", "a", "b"),
        (plain, gated), ErrorInfo("what", "why", "fix", ("dont",)), 1, 3,
    )


def sample_specs() -> Mapping[str, CommandSpec]:
    """A command for the sample steps: a subject, a required option, and two optional ones."""
    arguments = (
        ArgumentSpec("plan_id", (), True, "the plan", True, None),
        ArgumentSpec("reason", ("--reason",), True, "why", True, None),
        ArgumentSpec("mode", ("--mode",), False, "how", True, ("fast", "slow")),
        ArgumentSpec("force", ("--force",), False, "skip checks", False, None),
    )
    return {"c": CommandSpec("c", "a sample", arguments, True, "t", "plan_id")}


def sample_launch() -> Launch:
    return Launch(Path("/sample/manage.py"), Path("/sample"))


def _samples() -> list[dict[str, Any]]:
    bare = Outcome(Status.OK, "c", "ai:a")
    created = Outcome(Status.OK, "c", "ai:a", state=StateChange("s", None, "b"))
    specs, launch = sample_specs(), sample_launch()
    return [to_wire(envelope(o, specs, launch)) for o in (bare, created, full_sample())]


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


def arguments_schema(spec: CommandSpec) -> dict[str, Any]:
    return {
        "help": spec.help,
        "transition": spec.transition,
        "subject_argument": spec.subject_arg,
        "arguments": [
            {"name": a.dest, "flags": list(a.flags), "required": a.required, "help": a.help}
            for a in spec.arguments
        ],
    }


class Command(BaseCommand):
    help = "Show the JSON Schema of the envelope and the arguments of each command."

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        def execute(actor: Actor, state: str | None, records: tuple[Record, ...]) -> Outcome:
            commands = {n: arguments_schema(s) for n, s in sorted(ctx.specs.items())}
            builtins = {n: arguments_schema(s) for n, s in builtin_specs().items()}
            data = {"envelope": envelope_schema(), "commands": commands, "builtins": builtins}
            text = f"envelope schema; {len(commands)} app commands, {len(builtins)} built-in"
            return Outcome(Status.OK, "schema", "", text=text, data=data)

        return Plan(execute)
