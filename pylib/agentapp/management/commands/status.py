"""status: each subject's current state and the commands allowed now.

The state is folded from the ledger (R2) and the steps come from the machine for
the running actor (R3), so what is listed as allowed is allowed for whoever
asked.
"""

from __future__ import annotations

from typing import Any, assert_never

from agentapp.domain.actor import Actor
from agentapp.domain.machine import next_steps, project
from agentapp.domain.outcome import ErrorInfo, Outcome, Status
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand, CommandParser
from agentapp.management.builtin import BuiltinContext, Plan
from agentapp.management.envelope import (
    HumanStep,
    MayTake,
    OtherActorStep,
    StepView,
    step_view,
    step_wire,
)


def _views(
    ctx: BuiltinContext, actor: Actor, state: str | None, subject: str | None
) -> list[StepView]:
    steps = next_steps(ctx.machine, state, actor, subject)
    return [step_view(step, ctx.specs, ctx.launch) for step in steps]


def _entry(subject: str, state: str | None, views: list[StepView]) -> dict[str, Any]:
    return {"subject": subject, "state": state, "next": [step_wire(v) for v in views]}


def _line(subject: str, state: str | None, views: list[StepView]) -> str:
    allowed: list[str] = []
    needs: list[str] = []
    other: list[str] = []
    for view in views:
        match view.access:
            case MayTake():
                allowed.append(view.command)
            case HumanStep():
                needs.append(view.command)
            case OtherActorStep():
                other.append(view.command)
            case unknown:
                assert_never(unknown)
    parts = [f"{subject}: {state}"]
    parts.append("allowed: " + (", ".join(allowed) or "nothing"))
    if needs:
        parts.append("needs a human: " + ", ".join(needs))
    if other:
        parts.append("not for this actor: " + ", ".join(other))
    return "; ".join(parts)


class Command(BaseCommand):
    help = "Show each subject's current state and the commands allowed now."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("subject", nargs="?", help="Show only this subject.")

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        wanted: str | None = parsed.get("subject")

        def execute(actor: Actor, state: str | None, records: tuple[Record, ...]) -> Outcome:
            states = {s.id: s.state for s in project(records)}  # one fold for every subject
            known = tuple(states)
            if wanted is not None and wanted not in known:
                return Outcome(Status.FAILED, "status", "", error=ErrorInfo(
                    f"no subject named '{wanted}'", "no applied transition names it",
                    "run status without a subject to list the subjects that exist",
                ))
            entries: list[dict[str, Any]] = []
            lines: list[str] = []
            for subject in [wanted] if wanted else known:
                current = states[subject]
                views = _views(ctx, actor, current, subject)
                entries.append(_entry(subject, current, views))
                lines.append(_line(subject, current, views))
            # The steps that make a new subject, as the actor may take them now.
            new = [step_wire(v) for v in _views(ctx, actor, None, None)]
            text = "\n".join(lines) or "no subjects yet"
            return Outcome(Status.OK, "status", "", text=text, data={"subjects": entries, "new": new})

        return Plan(execute)
