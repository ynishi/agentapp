"""Audit use cases: read the ledger's records and answer questions about them.

Pure functions over records. They read nothing and write nothing; the built-in
``audit`` command hands them the records the execution path read under the lock.
A subject's records are those whose applied transition names it: a refused or
failed run applied no transition, so it belongs to no subject here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence, assert_never

from agentapp.domain.machine import applied
from agentapp.domain.record import BrokenAt, Record, RecordKind, Sound, verify


@dataclass(frozen=True)
class WhyEntry:
    """One applied transition of a subject: who, when, under which app version.

    It knows nothing of the wire; the ``audit`` command maps it to its own DTO.
    """

    seq: int
    actor: str
    time: str
    command: str
    transition: str
    from_state: str | None
    to_state: str
    app_version: str
    version_differs: bool  # the record was made under another app version than now


@dataclass(frozen=True)
class Verified:
    """The chain holds over ``records`` records."""

    records: int
    head: str | None  # hash of the last record; None only for an empty ledger


@dataclass(frozen=True)
class Broken:
    """The chain does not hold over ``records`` records."""

    records: int
    broken_seq: int  # the first record that does not hold


VerifyResult = Verified | Broken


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
    match verify(records):
        case Sound():
            return Verified(len(records), records[-1].hash if records else None)
        case BrokenAt(seq=seq):
            return Broken(len(records), seq)
        case unknown:
            assert_never(unknown)
