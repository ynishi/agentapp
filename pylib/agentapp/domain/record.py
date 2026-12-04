"""Record: one ledger entry, and the hash chain that links entries (R4).

A record is stored, and hashed, in its stored form: a storage DTO made by the
one mapper ``stored_body`` (and ``stored``, which adds the hash), turned into a
dict by ``plain``. ``from_dict`` reads that form back. The form is hashed, so
the bytes of an existing ledger must not change; ``tests/golden/ledger.jsonl``
pins them.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Sequence

from agentapp.domain.outcome import Status
from agentapp.domain.plain import WIRE, plain

GENESIS_PREV = "0" * 64


class RecordKind(Enum):
    CALL = "call"
    APP_CHANGED = "app-changed"


@dataclass(frozen=True)
class Invocation:
    """What was run. ``time`` and ``app_version`` are values given by the caller."""

    actor: str
    command: str
    args: tuple[str, ...]
    time: str
    app_version: str
    previous_version: str | None = None  # set on app-changed records

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Invocation:
        return cls(
            actor=raw["actor"],
            command=raw["command"],
            args=tuple(raw["args"]),
            time=raw["time"],
            app_version=raw["app_version"],
            previous_version=raw.get("previous_version"),
        )


Scalar = str | int | float | bool


class FieldError(ValueError):
    """A value that a record may not keep; ``name`` is the field it was given under."""

    def __init__(self, name: str, why: str) -> None:
        super().__init__(f"{name}: {why}")
        self.name = name
        self.why = why


@dataclass(frozen=True)
class Fields:
    """What a transition decided, as named scalar values (a viewpoint's title, say).

    Held as pairs ordered by name, so the value is immutable, can be hashed and
    always serializes the same way. ``Fields.of`` is the only place that judges
    whether a value may be kept; build one only through it.
    """

    pairs: tuple[tuple[str, Scalar], ...] = ()

    @classmethod
    def of(cls, mapping: Mapping[str, Any]) -> Fields:
        """The fields for ``mapping``; ``FieldError`` for a value that cannot be kept.

        A value must be a str, int, float or bool, and a float must be finite:
        the record is hashed over its JSON, which has no NaN or infinity.
        """
        if not isinstance(mapping, Mapping):
            raise FieldError("fields", f"must be a mapping, not {type(mapping).__name__}")
        for name, value in mapping.items():
            if not isinstance(name, str):
                raise FieldError(str(name), "a field name must be a string")
            if not isinstance(value, (str, int, float, bool)):
                raise FieldError(name, f"{type(value).__name__} is not a str, int, float or bool")
            if isinstance(value, float) and not math.isfinite(value):
                raise FieldError(name, f"{value} is not a finite number")
        return cls(tuple(sorted(mapping.items())))

    def get(self, name: str, default: Scalar | None = None) -> Scalar | None:
        return next((value for key, value in self.pairs if key == name), default)

    def as_dict(self) -> dict[str, Scalar]:
        return dict(self.pairs)


@dataclass(frozen=True)
class TransitionRef:
    """The transition a record applied. ``fields`` are the values it decided, if any."""

    subject: str
    transition: str
    from_state: str | None
    to_state: str
    fields: Fields = Fields()

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> TransitionRef:
        return cls(
            raw["subject"], raw["transition"], raw["from"], raw["to"],
            Fields.of(raw.get("fields", {})),
        )


@dataclass(frozen=True)
class Record:
    seq: int
    prev: str
    kind: RecordKind
    invocation: Invocation
    status: Status
    transition: TransitionRef | None
    hash: str

    def body(self) -> dict[str, Any]:
        """The stored form without the hash: what the hash is computed over."""
        return plain(stored_body(self))

    def to_dict(self) -> dict[str, Any]:
        """The stored form: the ledger's line for this record, as a dict."""
        return plain(stored(self))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Record:
        transition = raw.get("transition")
        return cls(
            seq=raw["seq"],
            prev=raw["prev"],
            kind=RecordKind(raw["kind"]),
            invocation=Invocation.from_dict(raw["invocation"]),
            status=Status(raw["status"]),
            transition=TransitionRef.from_dict(transition) if transition else None,
            hash=raw["hash"],
        )


# The stored form. Each DTO's fields are the keys it is stored under (a key that
# differs says so in its metadata), and ``plain`` turns it into the dict that is
# written and hashed. Key order does not matter: the line and the hash are both
# written with ``sort_keys``.

@dataclass(frozen=True)
class InvocationStored:
    actor: str
    command: str
    args: tuple[str, ...]
    time: str
    app_version: str
    previous_version: str | None  # null is written, not left out


@dataclass(frozen=True)
class TransitionStored:
    """A transition that decided no fields: it has no ``fields`` key at all."""

    subject: str
    transition: str
    from_state: str | None = field(metadata={WIRE: "from"})
    to_state: str = field(metadata={WIRE: "to"})


@dataclass(frozen=True)
class TransitionStoredWithFields:
    """A transition that decided fields. Its own type, not a subclass of
    ``TransitionStored``, so a match on one never takes the other."""

    subject: str
    transition: str
    from_state: str | None = field(metadata={WIRE: "from"})
    to_state: str = field(metadata={WIRE: "to"})
    fields: dict[str, Scalar]


@dataclass(frozen=True)
class RecordBody:
    """Everything a record stores except its hash: what the hash is computed over."""

    seq: int
    prev: str
    kind: str
    invocation: InvocationStored
    status: str
    transition: TransitionStored | TransitionStoredWithFields | None


@dataclass(frozen=True)
class RecordStored(RecordBody):
    """The whole stored record: the body and its hash."""

    hash: str


def stored_body(record: Record) -> RecordBody:
    """The one mapper from a record to its stored form (without the hash)."""
    invocation = record.invocation
    return RecordBody(
        seq=record.seq,
        prev=record.prev,
        kind=record.kind.value,
        # By keyword: most of these fields are ``str``, so a positional slip
        # would write (and hash) one value under another's key without an error.
        invocation=InvocationStored(
            actor=invocation.actor,
            command=invocation.command,
            args=invocation.args,
            time=invocation.time,
            app_version=invocation.app_version,
            previous_version=invocation.previous_version,
        ),
        status=record.status.value,
        transition=_transition_stored(record.transition) if record.transition else None,
    )


def stored(record: Record) -> RecordStored:
    """The stored form of ``record`` with its hash: the ledger's line."""
    body = stored_body(record)
    return RecordStored(
        seq=body.seq,
        prev=body.prev,
        kind=body.kind,
        invocation=body.invocation,
        status=body.status,
        transition=body.transition,
        hash=record.hash,
    )


def _transition_stored(ref: TransitionRef) -> TransitionStored | TransitionStoredWithFields:
    # ``fields`` is left out when there are none, so a record made without
    # fields hashes as it always did.
    if not ref.fields.pairs:
        return TransitionStored(
            subject=ref.subject, transition=ref.transition,
            from_state=ref.from_state, to_state=ref.to_state,
        )
    return TransitionStoredWithFields(
        subject=ref.subject, transition=ref.transition,
        from_state=ref.from_state, to_state=ref.to_state, fields=ref.fields.as_dict(),
    )


def compute_hash(body: dict[str, Any]) -> str:
    """SHA-256 over the key-sorted, compact JSON bytes of ``body``."""
    data = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def make_record(
    records: Sequence[Record],
    kind: RecordKind,
    invocation: Invocation,
    status: Status,
    transition: TransitionRef | None = None,
) -> Record:
    """Build the record that follows ``records``, linked to the last one."""
    prev = records[-1].hash if records else GENESIS_PREV
    unsealed = Record(len(records) + 1, prev, kind, invocation, status, transition, "")
    return Record(
        unsealed.seq, prev, kind, invocation, status, transition,
        compute_hash(unsealed.body()),
    )


@dataclass(frozen=True)
class Sound:
    """Every record holds."""


@dataclass(frozen=True)
class BrokenAt:
    """The chain does not hold from record ``seq`` on."""

    seq: int  # the first seq that does not hold


Verification = Sound | BrokenAt


def verify(records: Sequence[Record]) -> Verification:
    """R4: each record names the previous hash and carries its own correct hash."""
    prev = GENESIS_PREV
    for index, record in enumerate(records):
        intact = (
            record.seq == index + 1
            and record.prev == prev
            and record.hash == compute_hash(record.body())
        )
        if not intact:
            return BrokenAt(index + 1)
        prev = record.hash
    return Sound()
