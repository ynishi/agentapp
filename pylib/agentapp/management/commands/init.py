"""init: create the app's state directory under the project root.

Safe to run again: it changes nothing the second time. The run is recorded like
any other (R6), which is how a second ``init`` shows in the ledger.
"""

from __future__ import annotations

from typing import Any

from agentapp.domain.actor import Actor
from agentapp.domain.outcome import Outcome, Status
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand
from agentapp.management.builtin import BuiltinContext, Plan


class Command(BaseCommand):
    help = "Create the state directory of this app in the project root (safe to repeat)."

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        def execute(actor: Actor, state: str | None, records: tuple[Record, ...]) -> Outcome:
            created = not records
            text = (
                f"initialized the state of {ctx.package}" if created
                else f"{ctx.package} was already initialized; nothing changed"
            )
            return Outcome(
                Status.OK, "init", "", text=text,
                data={"app": ctx.package, "created": created},
            )

        return Plan(execute, creates_ledger=True)
