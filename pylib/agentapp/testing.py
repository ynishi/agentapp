"""A test Runtime: in-memory ledger, fixed clock, fixed hasher, fixed actor."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from agentapp.app.ports import LedgerHandle, LedgerMissing
from agentapp.domain.actor import DEFAULT_ACTOR, Actor
from agentapp.domain.record import Record
from agentapp.infra.runtime import Runtime


class MemoryLedger:
    """Same port shape as ``FileLedger``; holds the records in a list.

    ``present=False`` models a missing directory (``LedgerMissing``).
    """

    def __init__(self, records: list[Record] | None = None, present: bool = True) -> None:
        self.stored: list[Record] = list(records or [])
        self.present = present

    def exists(self) -> bool:
        return self.present

    def create(self) -> None:
        self.present = True

    @contextmanager
    def transact(self) -> Iterator[LedgerHandle]:
        if not self.present:
            raise LedgerMissing("memory ledger")
        yield self

    def records(self) -> list[Record]:
        return list(self.stored)

    def append(self, record: Record) -> None:
        self.stored.append(record)


class FixedClock:
    def __init__(self, value: str = "2026-01-01T00:00:00Z") -> None:
        self.value = value

    def now(self) -> str:
        return self.value


class FixedHasher:
    def __init__(self, value: str = "test-version") -> None:
        self.value = value

    def app_version(self) -> str:
        return self.value


class FixedActor:
    def __init__(self, actor: Actor = DEFAULT_ACTOR) -> None:
        self.value = actor

    def actor(self) -> Actor:
        return self.value


def make_test_runtime(
    actor: Actor = DEFAULT_ACTOR,
    ledger: MemoryLedger | None = None,
    version: str = "test-version",
    time: str = "2026-01-01T00:00:00Z",
) -> Runtime:
    return Runtime(
        ledger=ledger if ledger is not None else MemoryLedger(),
        clock=FixedClock(time),
        hasher=FixedHasher(version),
        actors=FixedActor(actor),
    )
