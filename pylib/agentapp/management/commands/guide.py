"""guide: the machine's states and transitions, the commands that take them and who may.

Listed in work order: from the transitions that create a subject, then each
state's outgoing transitions in turn, and last whatever cannot be reached. What
it prints is the app's ``AppContract``: the data is ``contract_data`` of it, and
the text is one line per transition, with the line to hand a person under each
transition only a person may take.
"""

from __future__ import annotations

from typing import Any

from agentapp.domain.actor import Actor
from agentapp.domain.outcome import Done
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand, for_ai
from agentapp.management.builtin import BuiltinContext, Plan
from agentapp.management.contract import (
    HumanOnly,
    PersonLine,
    TransitionEntry,
    app_contract,
)
from agentapp.management.envelope import contract_data


def _text_lines(entry: TransitionEntry) -> list[str]:
    source = " | ".join(entry.from_states) or "(new)"
    who = entry.who
    kinds = "human only" if isinstance(who, HumanOnly) else " or ".join(
        sorted(k.value for k in who.actors)
    )
    commands = ", ".join(entry.taken_by) or "no command yet"
    lines = [f"{entry.name}: {source} -> {entry.to_state} [{kinds}] via {commands}"]
    if isinstance(who, HumanOnly) and isinstance(who.hand_off, PersonLine):
        lines.append(f"  hand off: {who.hand_off.text}")
    return lines


@for_ai(reads=True)
class Command(BaseCommand):
    help = "Show the states and transitions, their commands and who may take them."

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        def execute(actor: Actor, records: tuple[Record, ...]) -> Done:
            contract = app_contract(
                ctx.package, ctx.summary, ctx.machine, ctx.specs, ctx.builtin_specs, ctx.launch
            )
            lines = [
                line for entry in contract.transitions for line in _text_lines(entry)
            ]
            text = "\n".join(["states: " + ", ".join(contract.states), *lines])
            return Done(text, contract_data(contract))

        return Plan(execute)
