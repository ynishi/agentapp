"""emit: the app's contract written for an agent: a skill, an AGENTS.md section or a hook.

It writes no file. The rendered text and the name to save it under are in the
envelope's ``data`` (``target``, ``filename``, ``content``, ``notes``), and the
``text`` says where to put it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from agentapp.domain.actor import Actor
from agentapp.domain.outcome import Outcome, Status
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand, CommandParser
from agentapp.management.builtin import BuiltinContext, Plan
from agentapp.management.contract import app_contract
from agentapp.management.emit import RENDERERS, TARGETS


@dataclass(frozen=True)
class Emitted:
    """What the envelope's ``data`` holds: the target, and what was rendered for it."""

    target: str
    filename: str
    content: str
    notes: str


class Command(BaseCommand):
    help = "Write what the app offers for an agent: a skill, an AGENTS.md section or a hook."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("target", choices=TARGETS, help="What to emit.")

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        target = parsed["target"]

        def execute(actor: Actor, state: str | None, records: tuple[Record, ...]) -> Outcome:
            contract = app_contract(ctx.package, ctx.summary, ctx.machine, ctx.specs, ctx.launch)
            rendered = RENDERERS[target](contract)
            emitted = Emitted(target, rendered.filename, rendered.content, rendered.notes)
            data = asdict(emitted)
            return Outcome(Status.OK, "emit", "", text=rendered.notes, data=data)

        return Plan(execute)
