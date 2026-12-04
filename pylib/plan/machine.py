"""The plan machine.

(none) -new-> draft -propose-> proposed -approve-> approved -start-> doing -done-> done

``approve`` and ``reject`` need a human; ``reject`` sends a proposal back to draft.
"""

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Transition

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN_ONLY = frozenset({ActorKind.HUMAN})

MACHINE = Machine(
    ("draft", "proposed", "approved", "doing", "done"),
    (
        Transition("new", (), "draft", BOTH),
        Transition("propose", ("draft",), "proposed", BOTH),
        Transition("approve", ("proposed",), "approved", HUMAN_ONLY),
        Transition("reject", ("proposed",), "draft", HUMAN_ONLY),
        Transition("start", ("approved",), "doing", BOTH),
        Transition("done", ("doing",), "done", BOTH),
    ),
)
