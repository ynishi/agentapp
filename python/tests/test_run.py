"""V-1: the one execution path (R5-R7, R9, R14) and what it leaves in the ledger."""

import dataclasses
import importlib
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from agentapp.app.ports import LedgerHandle
from agentapp.app.run import Call, Changing, Creates, Plain, run
from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.machine import AtSubject, Machine, Numbered, Transition
from agentapp.domain.outcome import Done, OkRun, Status
from agentapp.domain.record import (
    AppChangedEntry,
    CallEntry,
    Invocation,
    Record,
    Sound,
    Unapplied,
    app_version_of,
    applied,
    stored,
    verify,
)
from agentapp.infra.actor_env import EnvActor
from agentapp.infra.ledger_file import FileLedger
from agentapp.infra.runtime import Runtime, default_runtime, ledger_path
from agentapp.management import call_command, run_command, use_app
from agentapp.management.base import CommandError, Refused
from agentapp.testing import MemoryLedger, make_test_runtime
from tests.runapps import AI, RunAppCase


def statuses(records: list[Record]) -> list[str]:
    """The status each record is stored with."""
    return [stored(r).status for r in records]


def invocation_of(record: Record) -> Invocation:
    """What a call record ran (the record must be a call)."""
    assert isinstance(record.entry, CallEntry), record.entry
    return record.entry.invocation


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
        self.assertEqual(
            record.entry, CallEntry(invocation_of(record), Unapplied(Status.OK))
        )
        self.assertEqual(
            (invocation_of(record).command, invocation_of(record).actor), ("hello", "ai:bot")
        )
        self.assertEqual(result.envelope["record"], 1)

    def test_r6_a_failed_run_leaves_one_record(self) -> None:
        self.assertEqual(self.cli("fail").code, 3)
        self.assertEqual(statuses(self.ledger.stored), ["failed"])

    def test_r6_a_command_that_raises_leaves_one_record_and_a_traceback_on_stderr(self) -> None:
        result = self.cli("boom")
        self.assertEqual(result.code, 2)
        self.assertEqual(statuses(self.ledger.stored), ["unusable"])
        self.assertIn("ValueError: kaput", result.err)
        self.assertIn("Traceback", result.err)

    def test_r6_a_refused_run_leaves_one_record_and_does_not_call_handle(self) -> None:
        self.cli("new", "P-1")
        self.cli("propose", "P-1")
        before = list(self.calls)
        result = self.cli("approve", "P-1")
        self.assertEqual(result.code, 1)
        self.assertEqual(self.calls, before)
        self.assertEqual(statuses(self.ledger.stored)[-1], "refused")
        self.assertEqual(self.count(), 3)

    def test_r6_an_unknown_command_and_an_argument_error_leave_one_record_each(self) -> None:
        self.assertEqual(self.cli("nosuch").code, 2)
        self.assertEqual(self.cli("echo").code, 2)  # the required word is missing
        self.assertEqual(statuses(self.ledger.stored), ["unusable"] * 2)
        self.assertEqual(self.calls, [])

    def test_r6_help_and_version_leave_no_record(self) -> None:
        for words in ([], ["--help"], ["--version"], ["echo", "--help"], ["echo", "--version"]):
            self.assertEqual(self.cli(*words).code, 0, words)
        self.assertEqual(self.count(), 0)

    def test_r6_call_command_leaves_a_record_and_returns_the_handle_value(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            self.assertEqual(call_command("echo", "hi", loud=True), "hi")
        record = self.ledger.stored[0]
        self.assertEqual((invocation_of(record).command, statuses([record])), ("echo", ["ok"]))
        self.assertEqual(invocation_of(record).args, ("hi", "--loud=True"))

    def test_r6_call_command_that_is_refused_raises_refused_and_still_leaves_a_record(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            call_command("new", "P-1")
            call_command("propose", "P-1")
            with self.assertRaises(Refused):
                call_command("approve", "P-1")
        self.assertEqual(statuses(self.ledger.stored)[-1], "refused")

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
        self.assertEqual((outcome.result, outcome.record), (OkRun("hello\n", {}), 1))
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
        self.assertEqual(outcome.result, OkRun("", {"inner": "unusable"}))
        self.assertEqual(len(self.ledger.stored), 1)


class VersionTest(RunAppCase):
    def run_as(self, version: str) -> None:
        runtime = make_test_runtime(actor=AI, ledger=self.ledger, version=version)
        self.cli("hello", runtime=runtime)

    def test_r7_a_changed_version_adds_an_app_changed_record_before_the_call(self) -> None:
        self.run_as("v1")
        self.run_as("v1")
        self.run_as("v2")
        kinds = [(type(r.entry), app_version_of(r)) for r in self.ledger.stored]
        self.assertEqual(kinds, [
            (CallEntry, "v1"), (CallEntry, "v1"), (AppChangedEntry, "v2"), (CallEntry, "v2"),
        ])
        self.assertEqual(
            self.ledger.stored[2].entry,
            AppChangedEntry("ai:bot", "2026-01-01T00:00:00Z", "v2", "v1"),
        )
        self.assertEqual(verify(self.ledger.stored), Sound())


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
            self.assertEqual(verify(records), Sound())


class FoldedStateTest(RunAppCase):
    def test_the_state_is_folded_from_the_ledger_and_a_human_can_decide(self) -> None:
        self.cli("new", "P-1")
        self.cli("propose", "P-1")
        result = self.cli("approve", "P-1", runtime=self.as_human())
        self.assertEqual(
            result.envelope["state"], {"subject": "P-1", "from": "proposed", "to": "approved"}
        )

    def test_a_creating_run_given_no_id_gets_the_next_id_of_its_prefix(self) -> None:
        first = self.cli("spawn").envelope
        self.assertEqual(first["state"]["subject"], "S-1")
        (step,) = applied(self.ledger.stored)
        self.assertEqual((step.ref.subject, step.ref.to_state), ("S-1", "draft"))
        self.assertEqual(first["data"], {"subject": "S-1"})  # what the command read as self.ai.subject
        second = self.cli("spawn").envelope  # S-1 is taken, so the next one
        self.assertEqual((second["state"]["subject"], second["data"]), ("S-2", {"subject": "S-2"}))

    def test_a_creating_command_given_the_id_of_an_existing_subject_is_refused(self) -> None:
        self.cli("new", "P-1")
        self.cli("propose", "P-1")
        handled = len(self.calls)
        result = self.cli("new", "P-1")  # the caller names P-1 again
        self.assertEqual((result.code, result.envelope["status"]), (1, "refused"))
        self.assertIn("proposed", result.envelope["error"]["why"])
        self.assertEqual(len(self.calls), handled)  # handle() did not run
        self.assertEqual(len(self.ledger.stored), 3)
        self.assertEqual(applied(self.ledger.stored[2:]), ())
        status = self.cli("status", "P-1").envelope["data"]["subjects"][0]
        self.assertEqual(status["state"], "proposed")


class ExecutorTest(unittest.TestCase):
    """What ``run`` hands an executor: a plain one the actor and the records, a tied one the target too."""

    def runtime(self) -> Runtime:
        return make_test_runtime(actor=AI, ledger=MemoryLedger())

    def test_a_plain_executor_gets_the_actor_and_the_records_and_no_state(self) -> None:
        seen: list[tuple[Actor, tuple[Record, ...]]] = []

        def execute(actor: Actor, records: tuple[Record, ...]) -> Done:
            seen.append((actor, records))
            return Done("ok", {})

        outcome = run(Call("c", (), Plain(execute)), Machine((), ()), self.runtime())
        self.assertIsInstance(outcome.result, OkRun)
        self.assertEqual(seen, [(AI, ())])

    def test_a_tied_executor_of_a_creating_run_gets_the_next_id_decided_in_the_lock(self) -> None:
        make = Transition("make", (), "a", frozenset({ActorKind.AI}))
        machine = Machine(("a",), (make,), ids=Numbered("S"))
        runtime = self.runtime()
        targets: list[AtSubject] = []

        def execute(actor: Actor, target: AtSubject, records: tuple[Record, ...]) -> Done:
            targets.append(target)
            return Done("ok", {})  # no id comes back: ``run`` already has it

        call = Call("make", (), Changing(execute, Creates(make, Numbered("S"))))
        first, second = run(call, machine, runtime), run(call, machine, runtime)
        self.assertEqual(targets, [AtSubject("S-1", None), AtSubject("S-2", None)])
        self.assertEqual(
            [o.result.state.subject for o in (first, second)],  # type: ignore[union-attr]
            ["S-1", "S-2"],
        )


class RobustnessTest(RunAppCase):
    def test_a_ledger_that_cannot_be_opened_gives_an_envelope_not_a_traceback(self) -> None:
        class Unwritable(MemoryLedger):
            @contextmanager
            def transact(self) -> Iterator[LedgerHandle]:
                raise PermissionError("read-only file system")
                yield self  # pragma: no cover

        runtime = make_test_runtime(actor=AI, ledger=Unwritable())
        result = self.cli("hello", runtime=runtime)
        self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))
        self.assertIn("PermissionError", result.envelope["error"]["why"])
        self.assertEqual(self.calls, [])

    def test_a_bad_add_arguments_or_a_print_at_import_keeps_stdout_one_object(self) -> None:
        self.add_command("clash", (
            "from agentapp.management.base import BaseCommand\n"
            "print('loading clash')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('--verbosity')\n"
            "    def handle(self, *args, **options):\n"
            "        return None\n"
        ))
        for words in (("clash",), ("hello",)):
            result = self.cli(*words)
            self.assertIsInstance(result.envelope, dict)  # the whole of stdout parses
        self.assertEqual(self.cli("clash").envelope["status"], "unusable")
        self.assertEqual(self.cli("hello").code, 0)

    def test_data_that_is_not_strict_json_is_unusable(self) -> None:
        self.add_command("nan", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        return {'x': float('nan')}\n"
        ))
        result = self.cli("nan")
        self.assertEqual(result.envelope["status"], "unusable")
        self.assertNotIn("NaN", result.out)

    def test_data_whose_keys_cannot_be_sorted_together_is_unusable(self) -> None:
        self.add_command("mixed", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        return {1: 'a', 'b': 2}\n"
        ))
        result = self.cli("mixed")
        self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))

    def test_an_app_whose_machine_is_not_a_machine_is_unusable(self) -> None:
        (self.root / self.package / "machine.py").write_text("MACHINE = 'oops'\n")
        result = self.cli("hello")
        self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))
        self.assertIn("not a Machine", result.envelope["error"]["why"])


class ThreadTest(RunAppCase):
    def test_a_run_in_another_thread_waits_instead_of_being_called_nested(self) -> None:
        (self.root / self.package / "gate.py").write_text(
            "import threading\nINSIDE = threading.Event()\n"
        )
        self.add_command("slow", (
            "import time\n"
            "from agentapp.management.base import BaseCommand\n"
            "from ...gate import INSIDE\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        INSIDE.set()\n"
            "        time.sleep(0.05)\n"
        ))
        gate = importlib.import_module(f"{self.package}.gate")
        outcomes: list[Status] = []
        with use_app(self.package, runtime=self.runtime):
            worker = threading.Thread(target=lambda: outcomes.append(run_command("slow").status))
            worker.start()
            self.assertTrue(gate.INSIDE.wait(5))
            outcomes.append(run_command("hello").status)
            worker.join(5)
        self.assertEqual(outcomes, [Status.OK, Status.OK])
        self.assertEqual(len(self.ledger.stored), 2)
        self.assertEqual(verify(self.ledger.stored), Sound())


if __name__ == "__main__":
    unittest.main()
