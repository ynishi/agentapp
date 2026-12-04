"""status: each subject's current state and the commands allowed now.

The state is folded from the ledger (R2) and the steps come from the machine for
the running actor (R3), so what is listed as allowed is allowed for whoever
asked.
"""

from __future__ import annotations

from typing import Any

from agentapp.domain.actor import Actor
from agentapp.domain.machine import fold, next_steps
from agentapp.domain.outcome import ErrorInfo, Outcome, Status
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand, CommandParser
from agentapp.management.builtin import BuiltinContext, Plan


def subjects_in(records: tuple[Record, ...]) -> list[str]:
    """Subjects that have an applied transition, in order of first appearance."""
    seen: dict[str, None] = {}
    for record in records:
        if record.transition is not None and record.status is Status.OK:
            seen.setdefault(record.transition.subject)
    return list(seen)


def _entry(
    ctx: BuiltinContext, actor: Actor, records: tuple[Record, ...], subject: str
) -> dict[str, Any]:
    state = fold(records, subject)
    steps = next_steps(ctx.machine, state, actor, lambda t: ctx.command_for(t.name, subject))
    return {"subject": subject, "state": state, "next": [s.to_dict() for s in steps]}


def _creating(ctx: BuiltinContext, actor: Actor) -> list[dict[str, Any]]:
    """The steps that make a new subject, as the actor may take them now."""
    steps = next_steps(ctx.machine, None, actor, lambda t: ctx.command_for(t.name, None))
    return [s.to_dict() for s in steps]


def _line(entry: dict[str, Any]) -> str:
    allowed = [s["command"] for s in entry["next"] if s["allowed"]]
    needs = [s["command"] for s in entry["next"] if not s["allowed"]]
    parts = [f"{entry['subject']}: {entry['state']}"]
    parts.append("allowed: " + (", ".join(allowed) or "nothing"))
    if needs:
        parts.append("needs a human: " + ", ".join(needs))
    return "; ".join(parts)


class Command(BaseCommand):
    help = "Show each subject's current state and the commands allowed now."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("subject", nargs="?", help="Show only this subject.")

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        wanted: str | None = parsed.get("subject")

        def execute(actor: Actor, state: str | None, records: tuple[Record, ...]) -> Outcome:
            known = subjects_in(records)
            if wanted is not None and wanted not in known:
                return Outcome(Status.FAILED, "status", "", error=ErrorInfo(
                    f"no subject named '{wanted}'", "no applied transition names it",
                    "run status without a subject to list the subjects that exist",
                ))
            entries = [_entry(ctx, actor, records, s) for s in ([wanted] if wanted else known)]
            data = {"subjects": entries, "new": _creating(ctx, actor)}
            text = "\n".join(_line(e) for e in entries) or "no subjects yet"
            return Outcome(Status.OK, "status", "", text=text, data=data)

        return Plan(execute)
