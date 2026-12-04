"""Ports: what the use cases need from the outside world (R5).

The ledger port offers one exclusive transaction in which the caller reads all
records, decides, and appends. Everything else is a plain value source.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Protocol

from agentapp.domain.actor import Actor
from agentapp.domain.record import Record


class LedgerMissing(Exception):
    """The ledger's directory does not exist (``init`` has not run).

    Distinct from an empty ledger, which has a directory and no records.
    """


class LedgerBroken(Exception):
    """A ledger line cannot be read as a record. It is never dropped (R14)."""

    def __init__(self, line: int, reason: str) -> None:
        super().__init__(f"ledger line {line} is unreadable: {reason}")
        self.line = line  # 1-based line number
        self.reason = reason


class LedgerHandle(Protocol):
    """What the caller may do inside one transaction."""

    def records(self) -> list[Record]:
        """All records, oldest first. Raises ``LedgerBroken``."""
        ...

    def append(self, record: Record) -> None:
        """Add one record durably. Raises ``LedgerBroken`` if the tail is damaged."""
        ...


class LedgerStore(Protocol):
    def exists(self) -> bool:
        """True when the ledger's directory exists (the ledger may be empty)."""
        ...

    def create(self) -> None:
        """Create the directory and an empty ledger; do nothing if present."""
        ...

    def transact(self) -> AbstractContextManager[LedgerHandle]:
        """Hold the exclusive lock for the whole ``with`` block.

        Raises ``LedgerMissing`` on entry when ``exists()`` is false.
        """
        ...


class Clock(Protocol):
    def now(self) -> str:
        """UTC time as an ISO-8601 string."""
        ...


class SourceHasher(Protocol):
    def app_version(self) -> str:
        """Hash of the framework's and the app's source."""
        ...


class ActorSource(Protocol):
    def actor(self) -> Actor:
        """Who is running. Raises ``ValueError`` when the setting is malformed."""
        ...
