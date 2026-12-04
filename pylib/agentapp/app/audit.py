"""Audit use cases: read the ledger's records and answer questions about them.

Pure functions over records. They read nothing and write nothing; the built-in
``audit`` command hands them the records the execution path read under the lock.
A subject's records are those whose applied transition names it: a refused or
failed run applied no transition, so it belongs to no subject here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from agentapp.domain.machine import applied
from agentapp.domain.record import Record, RecordKind, verify


@dataclass(frozen=True)
class WhyEntry:
    """One applied transition of a subject: who, when, under which app version."""

    seq: int
    actor: str
    time: str
    command: str
    transition: str
    from_state: str | None
    to_state: str
    app_version: str
    version_differs: bool  # the record was made under another app version than now

    def to_dict(self) -> dict[str, Any]:
        return {
            "record": self.seq,
            "actor": self.actor,
            "time": self.time,
            "command": self.command,
            "transition": self.transition,
            "from": self.from_state,
            "to": self.to_state,
            "app_version": self.app_version,
            "version_differs": self.version_differs,
        }


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    records: int
    broken_seq: int | None = None  # the first record that does not hold
    head: str | None = None  # hash of the last record of a sound ledger


def log(
    records: Sequence[Record], subject: str | None = None, tail: int | None = None
) -> tuple[Record, ...]:
    """The records, oldest first; only a subject's, and only the last ``tail``."""
    chosen = [
        r for r in records
        if subject is None or (r.transition is not None and r.transition.subject == subject)
    ]
    if tail is not None:
        chosen = chosen[len(chosen) - tail:] if tail else []
    return tuple(chosen)


def why(
    records: Sequence[Record], subject: str, current_version: str
) -> tuple[WhyEntry, ...]:
    """The history of ``subject``: each applied transition, oldest first."""
    entries: list[WhyEntry] = []
    for record in records:
        ref = record.transition
        if record.kind is not RecordKind.CALL or not applied(record):
            continue
        if ref is None or ref.subject != subject:
            continue
        invocation = record.invocation
        entries.append(WhyEntry(
            record.seq, invocation.actor, invocation.time, invocation.command,
            ref.transition, ref.from_state, ref.to_state, invocation.app_version,
            invocation.app_version != current_version,
        ))
    return tuple(entries)


def check_chain(records: Sequence[Record]) -> VerifyResult:
    """R4 over the records: sound, or the number of the first record that does not hold."""
    result = verify(records)
    if not result.ok:
        return VerifyResult(False, len(records), result.broken_seq)
    return VerifyResult(True, len(records), None, records[-1].hash if records else None)
