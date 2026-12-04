"""guide: the machine's states and transitions, the commands that take them and who may.

Listed in work order: from the transitions that create a subject, then each
state's outgoing transitions in turn, and last whatever cannot be reached.
"""

from __future__ import annotations

from typing import Any, Mapping

from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.machine import Machine, Transition
from agentapp.domain.outcome import Outcome, Status
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand
from agentapp.management.builtin import BuiltinContext, Plan
from agentapp.management.registry import CommandSpec


def work_order(machine: Machine) -> tuple[tuple[str, ...], tuple[Transition, ...]]:
    """States and transitions in the order work meets them (ties in declaration order)."""
    states: list[str] = []
    ordered: list[Transition] = [t for t in machine.transitions if t.creates]
    queue = [t.to_state for t in ordered]
    while queue:
        state = queue.pop(0)
        if state in states:
            continue
        states.append(state)
        for transition in machine.transitions:
            if state in transition.from_states and transition not in ordered:
                ordered.append(transition)
                queue.append(transition.to_state)
    ordered += [t for t in machine.transitions if t not in ordered]
    states += [s for s in machine.states if s not in states]
    return tuple(states), tuple(ordered)


def _row(transition: Transition, specs: Mapping[str, CommandSpec]) -> dict[str, Any]:
    commands = sorted(n for n, s in specs.items() if s.transition == transition.name)
    kinds = sorted(k.value for k in transition.actors)
    return {
        "transition": transition.name,
        "from": list(transition.from_states),
        "to": transition.to_state,
        "commands": commands,
        "actors": kinds,
        "needs_human": transition.actors == frozenset({ActorKind.HUMAN}),
    }


def _text_line(row: dict[str, Any]) -> str:
    source = " | ".join(row["from"]) or "(new)"
    who = "human only" if row["needs_human"] else " or ".join(row["actors"])
    commands = ", ".join(row["commands"]) or "no command yet"
    return f"{row['transition']}: {source} -> {row['to']} [{who}] via {commands}"


class Command(BaseCommand):
    help = "Show the states and transitions, their commands and who may take them."

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        def execute(actor: Actor, state: str | None, records: tuple[Record, ...]) -> Outcome:
            states, transitions = work_order(ctx.machine)
            rows = [_row(t, ctx.specs) for t in transitions]
            text = "\n".join(["states: " + ", ".join(states), *map(_text_line, rows)])
            data = {"states": list(states), "transitions": rows}
            return Outcome(Status.OK, "guide", "", text=text, data=data)

        return Plan(execute)
