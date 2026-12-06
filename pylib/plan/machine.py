"""The plan machine.

(none) -new-> draft -propose-> proposed -approve-> approved -start-> doing -done-> done

``approve`` and ``reject`` need a human; ``reject`` sends a proposal back to draft.
"""

from typing import Mapping

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Transition

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN_ONLY = frozenset({ActorKind.HUMAN})

# States.
DRAFT = "draft"
PROPOSED = "proposed"
APPROVED = "approved"
DOING = "doing"
FINISHED = "done"

# Transitions; each command names its transition with one of these.
NEW = "new"
PROPOSE = "propose"
APPROVE = "approve"
REJECT = "reject"
START = "start"
DONE = "done"

# The fields a transition keeps in its record; ``new`` declares them with
# ``for_ai(keeps=KEEPS[NEW])``.
TITLE = "title"
KEEPS: Mapping[str, tuple[str, ...]] = {NEW: (TITLE,)}

MACHINE = Machine(
    (DRAFT, PROPOSED, APPROVED, DOING, FINISHED),
    (
        Transition(NEW, (), DRAFT, BOTH),
        Transition(PROPOSE, (DRAFT,), PROPOSED, BOTH),
        Transition(APPROVE, (PROPOSED,), APPROVED, HUMAN_ONLY),
        Transition(REJECT, (PROPOSED,), DRAFT, HUMAN_ONLY),
        Transition(START, (APPROVED,), DOING, BOTH),
        Transition(DONE, (DOING,), FINISHED, BOTH),
    ),
)
