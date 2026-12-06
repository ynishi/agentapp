"""audit: read what the ledger says. ``log``, ``why <subject>`` and ``verify``.

``verify`` is the one command that runs on a broken ledger (R14 exempts it). On
a sound ledger it is recorded like any other run. On a broken one it reports
which record (or line) is bad, exits 1, and appends nothing: a new record would
be glued onto a bad line or extend a bad chain.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, assert_never

from agentapp.app import audit
from agentapp.domain.actor import Actor
from agentapp.domain.outcome import Done, ErrorInfo, FailedRun
from agentapp.domain.plain import WIRE, plain
from agentapp.domain.record import Record, RecordStored, stored
from agentapp.management.base import BaseCommand, CommandError, CommandParser
from agentapp.management.builtin import BuiltinContext, LedgerUse, Plan

ACTIONS = ("log", "why", "verify")


# The wire: what each action prints as its data. Each form is a DTO and one
# mapper; ``plain`` is the only code that makes the dict of the framework's wire
# DTOs.

@dataclass(frozen=True)
class LogWire:
    # Each record in its stored form: the ledger's own line.
    records: tuple[RecordStored, ...]
    total: int


def _log_wire(chosen: tuple[Record, ...], total: int) -> LogWire:
    return LogWire(tuple(stored(r) for r in chosen), total)


@dataclass(frozen=True)
class WhyEntryWire:
    seq: int = field(metadata={WIRE: "record"})
    actor: str
    time: str
    command: str
    transition: str
    from_state: str | None = field(metadata={WIRE: "from"})
    to_state: str = field(metadata={WIRE: "to"})
    app_version: str
    version_differs: bool


def _why_entry_wire(entry: audit.WhyEntry) -> WhyEntryWire:
    return WhyEntryWire(
        entry.seq, entry.actor, entry.time, entry.command, entry.transition,
        entry.from_state, entry.to_state, entry.app_version, entry.version_differs,
    )


@dataclass(frozen=True)
class WhyWire:
    subject: str
    history: tuple[WhyEntryWire, ...]


def _why_wire(subject: str, entries: tuple[audit.WhyEntry, ...]) -> WhyWire:
    return WhyWire(subject, tuple(_why_entry_wire(e) for e in entries))


# A sound chain and a broken one have different keys (``head`` or
# ``broken_record``), so each is a variant of its own. ``ok`` is the tag.

@dataclass(frozen=True)
class VerifiedWire:
    records: int
    head: str | None
    ok: bool = field(default=True, init=False)


@dataclass(frozen=True)
class BrokenWire:
    records: int
    broken_record: int
    ok: bool = field(default=False, init=False)


def _verify_wire(result: audit.VerifyResult) -> VerifiedWire | BrokenWire:
    match result:
        case audit.Verified(records=count, head=head):
            return VerifiedWire(count, head)
        case audit.Broken(records=count, broken_seq=broken):
            return BrokenWire(count, broken)
        case unknown:
            assert_never(unknown)


def _log(records: tuple[Record, ...], parsed: dict[str, Any]) -> Done:
    chosen = audit.log(records, parsed["subject"], parsed["tail"])
    wire = _log_wire(chosen, len(records))
    # One line per record, read off its stored form: what the ledger line says.
    lines = [
        " ".join([str(r.seq), r.invocation.time, r.invocation.actor, r.invocation.command,
                  *r.invocation.args, "->", r.status])
        for r in wire.records
    ]
    return Done("\n".join(lines) or "no records", plain(wire))


def _why(
    records: tuple[Record, ...], parsed: dict[str, Any], current_version: str
) -> Done | FailedRun:
    subject = parsed["target"]
    entries = audit.why(records, subject, current_version)
    if not entries:
        return FailedRun(ErrorInfo(
            f"no history for '{subject}'", "no applied transition names it",
            "run status to list the subjects that exist",
        ))
    lines = [
        f"{e.seq} {e.time} {e.actor}: {e.transition} {e.from_state or 'none'} -> {e.to_state}"
        + (f" (app version {e.app_version[:12]} differs from now)" if e.version_differs else "")
        for e in entries
    ]
    return Done("\n".join(lines), plain(_why_wire(subject, entries)))


def _verify(records: tuple[Record, ...]) -> Done | FailedRun:
    wire = _verify_wire(audit.check_chain(records))
    match wire:
        case VerifiedWire(records=count):
            return Done(f"chain holds: {count} records", plain(wire))
        case BrokenWire(broken_record=broken):
            error = ErrorInfo(
                f"the chain breaks at record {broken}",
                f"record {broken} does not match its hash or its place in the chain",
                "repair the ledger from a copy you trust before anything else",
                ("do not delete or edit the ledger to get past this",),
            )
            return FailedRun(error, data=plain(wire))
        case unknown:
            assert_never(unknown)


class Command(BaseCommand):
    help = "Read the ledger: log, why <subject>, verify."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("action", choices=ACTIONS, help="What to read.")
        parser.add_argument("target", nargs="?", help="The subject, for why.")
        parser.add_argument("--subject", help="log: only this subject's transitions.")
        parser.add_argument("--tail", type=int, help="log: only the last N records.")

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        action = parsed["action"]
        if action == "why" and not parsed["target"]:
            raise CommandError("Error: audit why needs a subject")
        if parsed["tail"] is not None and parsed["tail"] < 0:
            raise CommandError("Error: --tail must not be negative")

        def execute(
            actor: Actor, state: str | None, records: tuple[Record, ...]
        ) -> Done | FailedRun:
            if action == "log":
                return _log(records, parsed)
            if action == "why":
                return _why(records, parsed, ctx.app_version())
            return _verify(records)

        return Plan(execute, LedgerUse.RAW if action == "verify" else LedgerUse.SOUND)
