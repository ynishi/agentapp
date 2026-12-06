"""Record: one ledger entry, and the hash chain that links entries (R4).

A record is its place in the chain (``seq``, ``prev``, ``hash``) and its
``entry``: a call (``CallEntry``), which applied a transition (``Applied``) or
did not (``Unapplied``, with the status of the run), or a change of the app's
version (``AppChangedEntry``). A pair of values no record has (a transition on
a refused call, a previous version on a call) cannot be built. Which records
applied a transition is answered in one place, ``applied``.

A record is stored, and hashed, in its stored form: a storage DTO made by the
one mapper ``stored_body`` (and ``stored``, which adds the hash), turned into a
dict by ``plain``. ``from_dict`` reads that form back, and refuses with
``ValueError`` a line whose values no record has. The form is hashed, so the
bytes of an existing ledger must not change; ``conformance/golden/ledger.jsonl``
pins them.

The stored form lives here, in the domain, because it is not an outside format:
it is part of R4. The hash of a record is defined over that form, so
``make_record`` (which seals a record) and ``verify`` (which checks one) must
build it themselves. What is outside is infra's (``infra/ledger_file.py``): the
bytes, the lines, the encoding and the file. ``from_dict`` takes the dict that
infra decoded, never bytes or a line.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Mapping, Sequence, assert_never

from agentapp.domain.outcome import Status
from agentapp.domain.plain import WIRE, plain

GENESIS_PREV = "0" * 64


class RecordKind(Enum):
    """The ``kind`` a record is stored under; the tag strings of the stored form only."""

    CALL = "call"
    APP_CHANGED = "app-changed"


# The command an app-changed record is stored under: the same word as its kind.
APP_CHANGED_COMMAND = RecordKind.APP_CHANGED.value


@dataclass(frozen=True)
class Invocation:
    """What was run. ``time`` and ``app_version`` are values given by the caller."""

    actor: str
    command: str
    args: tuple[str, ...]
    time: str
    app_version: str

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Invocation:
        return cls(
            actor=raw["actor"],
            command=raw["command"],
            args=tuple(raw["args"]),
            time=raw["time"],
            app_version=raw["app_version"],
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
class Applied:
    """The call applied ``ref``; such a run is ok."""

    ref: TransitionRef


@dataclass(frozen=True)
class Unapplied:
    """The call applied no transition; ``status`` is how the run ended (ok for a
    command with no transition)."""

    status: Status


Effect = Applied | Unapplied


@dataclass(frozen=True)
class CallEntry:
    """A run of a command (R6), and what it did to the subjects."""

    invocation: Invocation
    effect: Effect


@dataclass(frozen=True)
class AppChangedEntry:
    """The app's version moved from ``previous_version`` to ``app_version`` (R7)."""

    actor: str
    time: str
    app_version: str
    previous_version: str


Entry = CallEntry | AppChangedEntry


@dataclass(frozen=True)
class Record:
    seq: int
    prev: str
    entry: Entry
    hash: str

    def body(self) -> dict[str, Any]:
        """The stored form without the hash: what the hash is computed over."""
        return plain(stored_body(self))

    def to_dict(self) -> dict[str, Any]:
        """The stored form: the ledger's line for this record, as a dict."""
        return plain(stored(self))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Record:
        """The record a stored line holds, from the dict infra decoded it into.

        ``ValueError`` for a line whose values no record has (see ``_entry_from``).
        """
        return cls(seq=raw["seq"], prev=raw["prev"], entry=_entry_from(raw), hash=raw["hash"])


def _entry_from(raw: dict[str, Any]) -> Entry:
    """The entry of a stored line; the one place a line's kind and values are judged.

    A call with a ``previous_version``, a call that names a transition and is
    not ok, an app-changed record with another command, arguments, status or a
    transition than ``stored_body`` writes for one, or one without a previous
    version, is not a record: ``ValueError``. A call line without a
    ``previous_version`` key reads as one with null.
    """
    invocation = raw["invocation"]
    status = Status(raw["status"])
    transition = raw.get("transition")
    match RecordKind(raw["kind"]):
        case RecordKind.CALL:
            if invocation.get("previous_version") is not None:
                raise ValueError("a call record has a previous_version")
            call = Invocation.from_dict(invocation)
            if transition is None:
                return CallEntry(call, Unapplied(status))
            if status is not Status.OK:
                raise ValueError(f"a call record that is {status.value} names a transition")
            return CallEntry(call, Applied(TransitionRef.from_dict(transition)))
        case RecordKind.APP_CHANGED:
            written = (invocation["command"], tuple(invocation["args"]), status, transition)
            if written != (APP_CHANGED_COMMAND, (), Status.OK, None):
                raise ValueError(
                    "an app-changed record has another command, arguments, status or "
                    "transition than one is written with"
                )
            previous = invocation.get("previous_version")
            if not isinstance(previous, str):
                raise ValueError("an app-changed record has no previous_version")
            return AppChangedEntry(
                invocation["actor"], invocation["time"], invocation["app_version"], previous
            )
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class AppliedStep:
    """A record that applied a transition: the record, what ran, and ``ref``."""

    record: Record
    invocation: Invocation
    ref: TransitionRef


def applied(records: Iterable[Record]) -> tuple[AppliedStep, ...]:
    """The records that applied a transition, oldest first, and nothing else.

    The one place that answers which records applied a transition: only a call
    whose effect is ``Applied`` did.
    """
    steps: list[AppliedStep] = []
    for record in records:
        match record.entry:
            case CallEntry(invocation=invocation, effect=Applied(ref=ref)):
                steps.append(AppliedStep(record, invocation, ref))
            case CallEntry() | AppChangedEntry():
                pass
            case unknown:
                assert_never(unknown)
    return tuple(steps)


def app_version_of(record: Record) -> str:
    """The app version ``record`` was made under."""
    match record.entry:
        case CallEntry(invocation=invocation):
            return invocation.app_version
        case AppChangedEntry(app_version=version):
            return version
        case unknown:
            assert_never(unknown)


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
    """The one mapper from a record to its stored form (without the hash).

    The values an entry does not hold are written as constants here: a call
    has a null ``previous_version``; an app-changed record is stored as the
    command ``app-changed`` with no arguments, ok, and no transition.
    """
    # By keyword throughout: most of these fields are ``str``, so a positional
    # slip would write (and hash) one value under another's key without an error.
    transition: TransitionStored | TransitionStoredWithFields | None
    match record.entry:
        case CallEntry(invocation=invocation, effect=effect):
            kind = RecordKind.CALL
            stored_invocation = InvocationStored(
                actor=invocation.actor,
                command=invocation.command,
                args=invocation.args,
                time=invocation.time,
                app_version=invocation.app_version,
                previous_version=None,
            )
            match effect:
                case Applied(ref=ref):
                    status, transition = Status.OK, _transition_stored(ref)
                case Unapplied(status=status):
                    transition = None
                case unknown:
                    assert_never(unknown)
        case AppChangedEntry() as changed:
            kind = RecordKind.APP_CHANGED
            stored_invocation = InvocationStored(
                actor=changed.actor,
                command=APP_CHANGED_COMMAND,
                args=(),
                time=changed.time,
                app_version=changed.app_version,
                previous_version=changed.previous_version,
            )
            status, transition = Status.OK, None
        case unknown:
            assert_never(unknown)
    return RecordBody(
        seq=record.seq,
        prev=record.prev,
        kind=kind.value,
        invocation=stored_invocation,
        status=status.value,
        transition=transition,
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


def make_record(records: Sequence[Record], entry: Entry) -> Record:
    """Build the record of ``entry`` that follows ``records``, linked to the last one."""
    prev = records[-1].hash if records else GENESIS_PREV
    unsealed = Record(len(records) + 1, prev, entry, "")
    return Record(unsealed.seq, prev, entry, compute_hash(unsealed.body()))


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
