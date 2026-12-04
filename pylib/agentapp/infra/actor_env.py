"""ActorSource adapter: the ``AGENTAPP_ACTOR`` environment variable."""

from __future__ import annotations

import os
from typing import Mapping

from agentapp.domain.actor import Actor, parse_actor

ENV_VAR = "AGENTAPP_ACTOR"


class EnvActor:
    """``human:<name>`` or ``ai:<name>``; absent gives the default actor.

    A malformed value raises ``ValueError`` from ``parse_actor``.
    """

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = os.environ if environ is None else environ

    def actor(self) -> Actor:
        return parse_actor(self._environ.get(ENV_VAR))
