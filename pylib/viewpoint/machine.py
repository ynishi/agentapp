"""The viewpoint machine.

    (none) -propose-> proposed -adopt-> active -revise-> revising
                          |               |  ^             |
                          |               |  +--- adopt ---+
                          |               |  +-- decline --+
                          |               |                |
                          +-reject->      +-----retire-----+--> retired
                           rejected         (from active or revising)

``propose`` and ``revise`` are open to an AI. Everything else needs a human:
``adopt`` puts a proposal (or a revision) in force, ``reject`` ends a proposal
in ``rejected``, ``decline`` drops a revision and keeps the previous check, and
``retire`` takes a viewpoint out of force. The check in force stays in force
while a viewpoint is ``revising``, so an AI can change what is proposed but can
no longer take a viewpoint out of force on its own.
"""

from typing import Mapping

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Transition

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN_ONLY = frozenset({ActorKind.HUMAN})

# The one place the names of the states, the transitions and the fields a
# transition keeps are written.
PROPOSED = "proposed"
ACTIVE = "active"
REVISING = "revising"
REJECTED = "rejected"
RETIRED = "retired"

PROPOSE = "propose"
ADOPT = "adopt"
REJECT = "reject"
REVISE = "revise"
DECLINE = "decline"
RETIRE = "retire"

TITLE = "title"
CHECK = "check"

# Which fields each transition keeps in its record: the commands declare them
# with ``for_ai(keeps=KEEPS[...])``, and ``views`` reads them back from here.
KEEPS: Mapping[str, tuple[str, ...]] = {PROPOSE: (TITLE, CHECK), REVISE: (CHECK,)}

MACHINE = Machine(
    (PROPOSED, ACTIVE, REVISING, REJECTED, RETIRED),
    (
        Transition(PROPOSE, (), PROPOSED, BOTH),
        Transition(ADOPT, (PROPOSED, REVISING), ACTIVE, HUMAN_ONLY),
        Transition(REJECT, (PROPOSED,), REJECTED, HUMAN_ONLY),
        Transition(REVISE, (ACTIVE,), REVISING, BOTH),
        Transition(DECLINE, (REVISING,), ACTIVE, HUMAN_ONLY),
        Transition(RETIRE, (ACTIVE, REVISING), RETIRED, HUMAN_ONLY),
    ),
)
