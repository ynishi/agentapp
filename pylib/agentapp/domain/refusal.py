"""Refusal: why a transition is not open to an actor.

It sits apart from ``machine`` so that ``outcome`` can carry the reason in a
next step without importing the machine, which already imports ``outcome``.
"""

from __future__ import annotations

from enum import Enum


class RefusalReason(Enum):
    UNKNOWN_TRANSITION = "unknown transition"
    STATE_DIFFERS = "state differs"
    NEEDS_HUMAN = "needs human"  # a human may take it, and the actor is not one
    ACTOR_KIND = "actor kind not allowed"  # any other mismatch (an ai-only step for a human)
