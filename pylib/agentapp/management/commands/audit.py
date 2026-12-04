"""audit: read what the ledger says. ``log``, ``why <subject>`` and ``verify``.

``verify`` is the one command that runs on a broken ledger (R14 exempts it). On
a sound ledger it is recorded like any other run. On a broken one it reports
which record (or line) is bad, exits 1, and appends nothing: a new record would
be glued onto a bad line or extend a bad chain.
"""

from __future__ import annotations

from typing import Any

from agentapp.app import audit
from agentapp.domain.actor import Actor
from agentapp.domain.outcome import ErrorInfo, Outcome, Status
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand, CommandError, CommandParser
from agentapp.management.builtin import BuiltinContext, Plan

ACTIONS = ("log", "why", "verify")


def _log(records: tuple[Record, ...], parsed: dict[str, Any]) -> Outcome:
    chosen = audit.log(records, parsed["subject"], parsed["tail"])
    lines = [
        " ".join([str(r.seq), r.invocation.time, r.invocation.actor, r.invocation.command,
                  *r.invocation.args, "->", r.status.value])
        for r in chosen
    ]
    data = {"records": [r.to_dict() for r in chosen], "total": len(records)}
    return Outcome(Status.OK, "audit", "", text="\n".join(lines) or "no records", data=data)


def _why(
    records: tuple[Record, ...], parsed: dict[str, Any], current_version: str
) -> Outcome:
    subject = parsed["target"]
    entries = audit.why(records, subject, current_version)
    if not entries:
        return Outcome(Status.FAILED, "audit", "", error=ErrorInfo(
            f"no history for '{subject}'", "no applied transition names it",
            "run status to list the subjects that exist",
        ))
    lines = [
        f"{e.seq} {e.time} {e.actor}: {e.transition} {e.from_state or 'none'} -> {e.to_state}"
        + (f" (app version {e.app_version[:12]} differs from now)" if e.version_differs else "")
        for e in entries
    ]
    data = {"subject": subject, "history": [e.to_dict() for e in entries]}
    return Outcome(Status.OK, "audit", "", text="\n".join(lines), data=data)


def _verify(records: tuple[Record, ...]) -> Outcome:
    result = audit.check_chain(records)
    data: dict[str, Any] = {"ok": result.ok, "records": result.records}
    if result.ok:
        data["head"] = result.head
        text = f"chain holds: {result.records} records"
        return Outcome(Status.OK, "audit", "", text=text, data=data)
    data["broken_record"] = result.broken_seq
    error = ErrorInfo(
        f"the chain breaks at record {result.broken_seq}",
        f"record {result.broken_seq} does not match its hash or its place in the chain",
        "repair the ledger from a copy you trust before anything else",
        ("do not delete or edit the ledger to get past this",),
    )
    return Outcome(Status.FAILED, "audit", "", data=data, error=error)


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

        def execute(actor: Actor, state: str | None, records: tuple[Record, ...]) -> Outcome:
            if action == "log":
                return _log(records, parsed)
            if action == "why":
                return _why(records, parsed, ctx.app_version())
            return _verify(records)

        return Plan(execute, reads_raw=action == "verify")
