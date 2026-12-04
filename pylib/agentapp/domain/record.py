"""Record: one ledger entry, and the hash chain that links entries (R4)."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Sequence

from agentapp.domain.outcome import Status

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

    def to_dict(self) -> dict[str, Any]:
        return {
            "actor": self.actor,
            "command": self.command,
            "args": list(self.args),
            "time": self.time,
            "app_version": self.app_version,
            "previous_version": self.previous_version,
        }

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

    def to_dict(self) -> dict[str, Scalar]:
        """The form that goes into a record's JSON."""
        return self.as_dict()


@dataclass(frozen=True)
class TransitionRef:
    """The transition a record applied. ``fields`` are the values it decided, if any."""

    subject: str
    transition: str
    from_state: str | None
    to_state: str
    fields: Fields = Fields()

    def to_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "subject": self.subject,
            "transition": self.transition,
            "from": self.from_state,
            "to": self.to_state,
        }
        # Left out when empty, so a record made without fields hashes as it always did.
        if self.fields.pairs:
            body["fields"] = self.fields.to_dict()
        return body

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
        """Everything except the hash itself."""
        return {
            "seq": self.seq,
            "prev": self.prev,
            "kind": self.kind.value,
            "invocation": self.invocation.to_dict(),
            "status": self.status.value,
            "transition": self.transition.to_dict() if self.transition else None,
        }

    def to_dict(self) -> dict[str, Any]:
        return {**self.body(), "hash": self.hash}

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
class Verification:
    ok: bool
    broken_seq: int | None = None  # the first seq that does not hold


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
            return Verification(False, index + 1)
        prev = record.hash
    return Verification(True)
