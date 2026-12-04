"""V-1: the one execution path (R5-R7, R9, R14) and what it leaves in the ledger."""

import dataclasses
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from agentapp.app.ports import LedgerHandle
from agentapp.domain.outcome import Status
from agentapp.domain.record import Record, RecordKind, verify
from agentapp.infra.actor_env import EnvActor
from agentapp.infra.ledger_file import FileLedger
from agentapp.infra.runtime import default_runtime, ledger_path
from agentapp.management import call_command, run_command, use_app
from agentapp.management.base import CommandError, Refused
from agentapp.testing import MemoryLedger, make_test_runtime
from tests.runapps import AI, RunAppCase


class TracingLedger(MemoryLedger):
    """Logs when the lock is taken, when records are read or added, and when it is released."""

    def __init__(self, events: list[str]) -> None:
        super().__init__()
        self.events = events

    @contextmanager
    def transact(self) -> Iterator[LedgerHandle]:
        self.events.append("lock")
        try:
            with super().transact() as handle:
                yield handle
        finally:
            self.events.append("unlock")

    def records(self) -> list[Record]:
        self.events.append("read")
        return super().records()

    def append(self, record: Record) -> None:
        self.events.append("append")
        super().append(record)


class LockTest(RunAppCase):
    def test_r5_the_lock_is_held_from_reading_through_handle_to_appending(self) -> None:
        events = self.calls  # handle() appends the actor's name to the same list
        runtime = make_test_runtime(actor=AI, ledger=TracingLedger(events))
        self.cli("hello", runtime=runtime)
        self.assertEqual(events, ["lock", "read", "bot", "append", "unlock"])


class RecordTest(RunAppCase):
    def count(self) -> int:
        return len(self.ledger.stored)

    def test_r6_a_successful_run_leaves_one_call_record(self) -> None:
        result = self.cli("hello")
        self.assertEqual((result.code, self.count()), (0, 1))
        record = self.ledger.stored[0]
        self.assertEqual(record.kind, RecordKind.CALL)
        self.assertEqual(
            (record.invocation.command, str(record.invocation.actor), record.status),
            ("hello", "ai:bot", Status.OK),
        )
        self.assertEqual(result.envelope["record"], 1)

    def test_r6_a_failed_run_leaves_one_record(self) -> None:
        self.assertEqual(self.cli("fail").code, 3)
        self.assertEqual([r.status for r in self.ledger.stored], [Status.FAILED])

    def test_r6_a_command_that_raises_leaves_one_record_and_a_traceback_on_stderr(self) -> None:
        result = self.cli("boom")
        self.assertEqual(result.code, 2)
        self.assertEqual([r.status for r in self.ledger.stored], [Status.UNUSABLE])
        self.assertIn("ValueError: kaput", result.err)
        self.assertIn("Traceback", result.err)

    def test_r6_a_refused_run_leaves_one_record_and_does_not_call_handle(self) -> None:
        self.cli("new", "P-1")
        self.cli("propose", "P-1")
        before = list(self.calls)
        result = self.cli("approve", "P-1")
        self.assertEqual(result.code, 1)
        self.assertEqual(self.calls, before)
        self.assertEqual(self.ledger.stored[-1].status, Status.REFUSED)
        self.assertEqual(self.count(), 3)

    def test_r6_an_unknown_command_and_an_argument_error_leave_one_record_each(self) -> None:
        self.assertEqual(self.cli("nosuch").code, 2)
        self.assertEqual(self.cli("echo").code, 2)  # the required word is missing
        self.assertEqual([r.status for r in self.ledger.stored], [Status.UNUSABLE] * 2)
        self.assertEqual(self.calls, [])

    def test_r6_help_and_version_leave_no_record(self) -> None:
        for words in ([], ["--help"], ["--version"], ["echo", "--help"], ["echo", "--version"]):
            self.assertEqual(self.cli(*words).code, 0, words)
        self.assertEqual(self.count(), 0)

    def test_r6_call_command_leaves_a_record_and_returns_the_handle_value(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            self.assertEqual(call_command("echo", "hi", loud=True), "hi")
        record = self.ledger.stored[0]
        self.assertEqual((record.invocation.command, record.status), ("echo", Status.OK))
        self.assertEqual(record.invocation.args, ("hi", "--loud=True"))

    def test_r6_call_command_that_is_refused_raises_refused_and_still_leaves_a_record(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            call_command("new", "P-1")
            call_command("propose", "P-1")
            with self.assertRaises(Refused):
                call_command("approve", "P-1")
        self.assertEqual([r.status for r in self.ledger.stored][-1], Status.REFUSED)

    def test_call_command_follows_the_documented_errors_and_leaves_records(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            with self.assertRaises(CommandError) as failed:
                call_command("fail")
            self.assertEqual(failed.exception.returncode, 3)
            with self.assertRaisesRegex(CommandError, "^Error: "):
                call_command("echo")
            with self.assertRaises(ValueError):
                call_command("boom")
            with self.assertRaises(CommandError):
                call_command("requires")  # required option not given
            self.assertEqual(call_command("requires", must="x"), "got x")
        self.assertEqual(len(self.ledger.stored), 5)

    def test_run_command_returns_an_outcome_and_a_stdout_option_gets_the_text(self) -> None:
        import io

        sink = io.StringIO()
        with use_app(self.package, runtime=self.runtime):
            outcome = run_command("hello", stdout=sink)
        self.assertEqual((outcome.status, outcome.record, outcome.text), (Status.OK, 1, "hello\n"))
        self.assertEqual(sink.getvalue(), "hello\n")

    def test_call_command_outside_a_binding_is_an_error(self) -> None:
        with self.assertRaises(RuntimeError):
            call_command("hello")

    def test_a_command_started_from_inside_a_command_is_unusable_not_a_deadlock(self) -> None:
        self.add_command("nested", (
            "from agentapp.management import run_command\n"
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        return {'inner': run_command('hello').status.value}\n"
        ))
        with use_app(self.package, runtime=self.runtime):
            outcome = run_command("nested")
        self.assertEqual(outcome.data, {"inner": "unusable"})
        self.assertEqual(len(self.ledger.stored), 1)


class VersionTest(RunAppCase):
    def run_as(self, version: str) -> None:
        runtime = make_test_runtime(actor=AI, ledger=self.ledger, version=version)
        self.cli("hello", runtime=runtime)

    def test_r7_a_changed_version_adds_an_app_changed_record_before_the_call(self) -> None:
        self.run_as("v1")
        self.run_as("v1")
        self.run_as("v2")
        kinds = [(r.kind, r.invocation.app_version) for r in self.ledger.stored]
        self.assertEqual(kinds, [
            (RecordKind.CALL, "v1"), (RecordKind.CALL, "v1"),
            (RecordKind.APP_CHANGED, "v2"), (RecordKind.CALL, "v2"),
        ])
        changed = self.ledger.stored[2]
        self.assertEqual(changed.invocation.previous_version, "v1")
        self.assertTrue(verify(self.ledger.stored).ok)


class BrokenLedgerTest(RunAppCase):
    def test_r14_a_ledger_that_fails_its_chain_makes_the_run_unusable_and_runs_nothing(self) -> None:
        self.cli("hello")
        bad = dataclasses.replace(self.ledger.stored[0], hash="0" * 64)
        self.ledger.stored[0] = bad
        result = self.cli("hello")
        self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))
        self.assertIn("ledger", result.envelope["error"]["what"])
        self.assertEqual((len(self.calls), len(self.ledger.stored)), (1, 1))

    def test_r14_a_missing_ledger_is_unusable_with_a_fix_and_runs_nothing(self) -> None:
        self.ledger.present = False
        result = self.cli("hello")
        self.assertEqual(result.code, 2)
        self.assertIn("init", result.envelope["error"]["fix"])
        self.assertEqual((self.calls, self.ledger.stored), ([], []))
        self.assertIsNone(result.envelope["record"])

    def test_r14_a_malformed_actor_setting_is_unusable_and_runs_nothing(self) -> None:
        runtime = dataclasses.replace(
            self.runtime, actors=EnvActor({"AGENTAPP_ACTOR": "nobody"})
        )
        result = self.cli("hello", runtime=runtime)
        self.assertEqual(result.code, 2)
        self.assertIn("AGENTAPP_ACTOR", result.envelope["error"]["fix"])
        self.assertEqual((self.calls, self.ledger.stored), ([], []))

    def test_r14_a_cut_short_last_line_in_a_file_ledger_stops_the_next_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = default_runtime(Path(tmp), self.package, environ={})
            runtime.ledger.create()
            self.assertEqual(self.cli("hello", runtime=runtime).code, 0)
            path = ledger_path(Path(tmp), self.package)
            path.write_bytes(path.read_bytes()[:-20])
            result = self.cli("hello", runtime=runtime)
            self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))
            self.assertEqual(len(self.calls), 1)


class FileLedgerTest(RunAppCase):
    def test_a_run_leaves_the_ledger_and_nothing_else_in_the_state_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = default_runtime(Path(tmp), self.package, self.root / self.package, {})
            runtime.ledger.create()
            for words in (["hello"], ["new", "P-1"], ["boom"]):
                self.cli(*words, runtime=runtime)
            path = ledger_path(Path(tmp), self.package)
            self.assertEqual([p.name for p in path.parent.iterdir()], ["ledger.jsonl"])
            with FileLedger(path).transact() as handle:
                records = handle.records()
            self.assertEqual(len(records), 3)
            self.assertTrue(verify(records).ok)


class FoldedStateTest(RunAppCase):
    def test_the_state_is_folded_from_the_ledger_and_a_human_can_decide(self) -> None:
        self.cli("new", "P-1")
        self.cli("propose", "P-1")
        result = self.cli("approve", "P-1", runtime=self.as_human())
        self.assertEqual(
            result.envelope["state"], {"subject": "P-1", "from": "proposed", "to": "approved"}
        )

    def test_a_creating_command_without_a_subject_argument_names_the_subject_in_its_data(self) -> None:
        result = self.cli("spawn")
        self.assertEqual(result.envelope["state"]["subject"], "S-1")
        self.assertEqual(self.ledger.stored[0].transition.to_state, "draft")  # type: ignore[union-attr]


if __name__ == "__main__":
    unittest.main()
