"""The viewpoint machine.

(none) -propose-> proposed -adopt-> active -retire-> retired

``adopt``, ``reject`` and ``retire`` need a human; ``reject`` ends a proposal in
``rejected``; ``revise`` sends an active viewpoint back to ``proposed``, so a
changed viewpoint must be adopted again.
"""

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Transition

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN_ONLY = frozenset({ActorKind.HUMAN})

MACHINE = Machine(
    ("proposed", "active", "rejected", "retired"),
    (
        Transition("propose", (), "proposed", BOTH),
        Transition("adopt", ("proposed",), "active", HUMAN_ONLY),
        Transition("reject", ("proposed",), "rejected", HUMAN_ONLY),
        Transition("revise", ("active",), "proposed", BOTH),
        Transition("retire", ("active",), "retired", HUMAN_ONLY),
    ),
)
