"""Actor: who runs a command, an AI or a human, and under which name."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable


class ActorKind(Enum):
    AI = "ai"
    HUMAN = "human"


def human_only(actors: Iterable[ActorKind]) -> bool:
    """Only a person may act: the kinds are exactly ``{HUMAN}``.

    This is the one place that decides it, whoever is asking: the actor that
    runs now does not matter, so an AI's step that needs a person and a
    person's own step are both human only.
    """
    return frozenset(actors) == frozenset({ActorKind.HUMAN})


def actor_text(kind: ActorKind, name: str) -> str:
    """How an actor is written, ``human:alice``; ``parse_actor`` reads it back.

    An empty ``name`` gives the prefix alone (``human:``), for a caller that
    fills the name in later.
    """
    return f"{kind.value}:{name}"


@dataclass(frozen=True)
class Actor:
    kind: ActorKind
    name: str

    def __str__(self) -> str:
        return actor_text(self.kind, self.name)


# R13: an actor that is not stated is an AI. A human must be stated.
DEFAULT_ACTOR = Actor(ActorKind.AI, "unknown")


def parse_actor(text: str | None) -> Actor:
    """Parse ``human:alice`` or ``ai:bot``; ``None`` or blank gives ``DEFAULT_ACTOR``.

    Reading the environment is the caller's job; this function only parses the
    value it is given. A malformed value raises ``ValueError`` rather than
    silently becoming something else.
    """
    if text is None or not text.strip():
        return DEFAULT_ACTOR
    kind_text, sep, name = text.strip().partition(":")
    kinds = {kind.value: kind for kind in ActorKind}
    if not sep or kind_text not in kinds or not name.strip():
        raise ValueError(
            f"actor must look like 'human:<name>' or 'ai:<name>', got {text!r}"
        )
    return Actor(kinds[kind_text], name.strip())
