"""Verdict: whether a transition is open to an actor, and if not, why.

A verdict is one of four variants, so a refusal carries exactly the reason it
has and nothing else. ``machine._verdict`` is the only function that makes one.

It sits apart from ``machine`` so that ``outcome`` can carry the verdict in a
next step without importing the machine, which already imports ``outcome``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Allowed:
    """The actor may take the transition now."""


@dataclass(frozen=True)
class StateDiffers:
    """The subject's state does not fit the transition."""

    message: str


@dataclass(frozen=True)
class NeedsHuman:
    """Only a person may take it, and the actor is not one."""

    message: str


@dataclass(frozen=True)
class NotForActor:
    """Any other mismatch of the actor's kind (an ai-only step for a human)."""

    message: str


Verdict = Allowed | StateDiffers | NeedsHuman | NotForActor

# What a next step can carry: a step is listed only when the state fits, so
# ``StateDiffers`` cannot be one.
StepVerdict = Allowed | NeedsHuman | NotForActor
