"""What a transition keeps from its arguments, and the subjects folded from the ledger."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout

from agentapp.app.ports import LedgerBroken
from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.machine import project
from agentapp.domain.outcome import AppliedRun, Status
from agentapp.domain.record import (
    Record,
    Sound,
    TransitionRef,
    applied,
    make_record,
    stored,
    verify,
)
from agentapp.infra.ledger_file import encode_record, parse_ledger
from agentapp.management import run_command, run_from_argv, use_app
from agentapp.testing import MemoryLedger, make_test_runtime
from tests.domain.samples import call, invocation
from tests.management.apps import AppTestCase
from tests.runapps import Result

AI = Actor(ActorKind.AI, "bot")
HUMAN = Actor(ActorKind.HUMAN, "alice")

MACHINE_PY = '''\
from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Numbered, Transition

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN_ONLY = frozenset({ActorKind.HUMAN})

MACHINE = Machine(
    ("proposed", "active"),
    (
        Transition("propose", (), "proposed", BOTH, keeps=("title", "check")),
        Transition("adopt", ("proposed",), "active", HUMAN_ONLY),
        Transition("revise", ("active",), "proposed", BOTH, keeps=("check",)),
        Transition("tag", ("proposed", "active"), "proposed", BOTH, keeps=("labels",)),
        Transition("rate", ("proposed", "active"), "proposed", BOTH, keeps=("score", "weight")),
    ),
    ids=Numbered("V"),
)
'''

HEADER = "from agentapp.management.base import BaseCommand, for_ai\n\n\n"

COMMANDS = {
    "propose": HEADER + (
        "@for_ai(transition='propose')\n"
        "class Command(BaseCommand):\n"
        "    def add_arguments(self, parser):\n"
        "        parser.add_argument('title')\n"
        "        parser.add_argument('--check', required=True)\n"
        "    def handle(self, *args, **options):\n"
        "        return {'subject': self.ai.subject, 'title': 'from handle', 'check': 'from handle'}\n"
    ),
    "adopt": HEADER + (
        "@for_ai(transition='adopt', subject='viewpoint_id')\n"
        "class Command(BaseCommand):\n"
        "    def add_arguments(self, parser):\n"
        "        parser.add_argument('viewpoint_id')\n"
        "    def handle(self, *args, **options):\n"
        "        return {}\n"
    ),
    "revise": HEADER + (
        "@for_ai(transition='revise', subject='viewpoint_id')\n"
        "class Command(BaseCommand):\n"
        "    def add_arguments(self, parser):\n"
        "        parser.add_argument('viewpoint_id')\n"
        "        parser.add_argument('--check', required=True)\n"
        "    def handle(self, *args, **options):\n"
        "        return {}\n"
    ),
    # Keeps a list: a record cannot hold it, so the run must not start.
    "tag": HEADER + (
        "@for_ai(transition='tag', subject='viewpoint_id')\n"
        "class Command(BaseCommand):\n"
        "    def add_arguments(self, parser):\n"
        "        parser.add_argument('viewpoint_id')\n"
        "        parser.add_argument('labels', nargs='+')\n"
        "    def handle(self, *args, **options):\n"
        "        raise AssertionError('handle must not run')\n"
    ),
    # Keeps typed values.
    "rate": HEADER + (
        "@for_ai(transition='rate', subject='viewpoint_id')\n"
        "class Command(BaseCommand):\n"
        "    def add_arguments(self, parser):\n"
        "        parser.add_argument('viewpoint_id')\n"
        "        parser.add_argument('--score', type=int, required=True)\n"
        "        parser.add_argument('--weight', type=float, required=True)\n"
        "    def handle(self, *args, **options):\n"
        "        return {}\n"
    ),
    # Reads the folded subjects, as a command that reports on subjects would.
    "peek": HEADER + (
        "@for_ai\n"
        "class Command(BaseCommand):\n"
        "    def add_arguments(self, parser):\n"
        "        parser.add_argument('viewpoint_id')\n"
        "    def handle(self, *args, **options):\n"
        "        found = self.ai.subjects[options['viewpoint_id']]\n"
        "        return {'state': found.state, 'fields': found.last_kept.as_dict(),\n"
        "                'ids': list(self.ai.subjects)}\n"
    ),
}


class KeepsCase(AppTestCase):
    def setUp(self) -> None:
        super().setUp()
        (self.root / self.package / "machine.py").write_text(MACHINE_PY)
        for name, source in COMMANDS.items():
            self.add_command(name, source)
        self.ledger = MemoryLedger()

    def cli(self, *words: str, actor: Actor = AI) -> Result:
        runtime = make_test_runtime(actor=actor, ledger=self.ledger)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_from_argv(["manage.py", *words], app=self.package, runtime=runtime)
        return Result(code, out.getvalue(), err.getvalue())

    def last_ref(self) -> TransitionRef:
        """The transition the last record applied (it must have applied one)."""
        (step,) = applied(self.ledger.stored[-1:])
        return step.ref


class KeepsInTheLedgerTest(KeepsCase):
    def test_the_values_kept_are_the_parsed_input_not_what_handle_returned(self) -> None:
        result = self.cli("propose", "Errors documented", "--check", "docs raise errors")
        self.assertEqual(result.code, 0, result.out)
        self.assertEqual(
            self.last_ref().fields.as_dict(),
            {"title": "Errors documented", "check": "docs raise errors"},
        )
        written = self.ledger.stored[-1].to_dict()["transition"]["fields"]
        self.assertEqual(list(written), ["check", "title"])

    def test_typed_values_are_kept_as_they_were_parsed(self) -> None:
        self.cli("propose", "T", "--check", "c")
        result = self.cli("rate", "V-1", "--score", "3", "--weight", "0.5")
        self.assertEqual(result.code, 0, result.out)
        self.assertEqual(self.last_ref().fields.as_dict(), {"score": 3, "weight": 0.5})

    def test_a_call_from_code_keeps_the_parsed_value_not_the_keyword_as_given(self) -> None:
        runtime = make_test_runtime(actor=AI, ledger=self.ledger)
        with use_app(self.package, runtime=runtime):
            run_command("propose", "T", check="c")
            outcome = run_command("rate", "V-1", score="7", weight="0.5")
        self.assertEqual(outcome.status.value, "ok")
        self.assertEqual(self.last_ref().fields.as_dict(), {"score": 7, "weight": 0.5})

    def test_a_command_that_keeps_nothing_leaves_a_record_without_fields(self) -> None:
        self.cli("propose", "T", "--check", "c")
        self.cli("adopt", "V-1", actor=HUMAN)
        record = self.ledger.stored[-1]
        self.assertEqual(self.last_ref().fields.pairs, ())
        self.assertNotIn("fields", record.to_dict()["transition"])

    def test_keeping_an_argument_parsed_into_a_list_is_found_at_discovery(self) -> None:
        self.cli("propose", "T", "--check", "c")
        result = self.cli("tag", "V-1", "a", "b")
        envelope = result.envelope
        self.assertEqual((result.code, envelope["status"]), (2, "unusable"))
        self.assertIn("keeps an argument it cannot", envelope["error"]["what"])
        self.assertIn("labels", envelope["error"]["why"])
        self.assertIn("one value", envelope["error"]["fix"])
        last = stored(self.ledger.stored[-1])
        self.assertEqual((last.status, last.transition), ("unusable", None))
        self.assertEqual(len(self.ledger.stored), 2)

    def test_a_float_that_is_not_finite_makes_the_run_unusable(self) -> None:
        self.cli("propose", "T", "--check", "c")
        result = self.cli("rate", "V-1", "--score", "1", "--weight", "nan")
        self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))
        self.assertIn("weight", result.envelope["error"]["what"])
        self.assertEqual(applied(self.ledger.stored[-1:]), ())


class SubjectsInACommandTest(KeepsCase):
    def peek(self) -> dict:  # type: ignore[type-arg]
        result = self.cli("peek", "V-1")
        self.assertEqual(result.code, 0, result.out)
        return result.envelope["data"]  # type: ignore[no-any-return]

    def test_after_propose_adopt_revise_the_title_is_the_first_and_the_check_the_last(self) -> None:
        self.cli("propose", "Errors documented", "--check", "first check")
        self.assertEqual(self.cli("adopt", "V-1", actor=HUMAN).code, 0)
        self.assertEqual(self.cli("revise", "V-1", "--check", "second check").code, 0)
        self.assertEqual(self.peek(), {
            "state": "proposed",
            "fields": {"title": "Errors documented", "check": "second check"},
            "ids": ["V-1"],
        })
        self.assertEqual(verify(self.ledger.stored), Sound())

    def test_a_refused_revise_leaves_the_kept_value_alone(self) -> None:
        self.cli("propose", "T", "--check", "first")
        self.assertEqual(self.cli("revise", "V-1", "--check", "second").code, 1)  # not active yet
        self.assertEqual(self.peek()["fields"], {"title": "T", "check": "first"})

    def test_a_ledger_made_before_fields_existed_folds_and_verifies(self) -> None:
        old: list[Record] = []
        for command, from_state, to_state in (
            ("propose", None, "proposed"), ("adopt", "proposed", "active"),
        ):
            ref = TransitionRef("V-1", command, from_state, to_state)
            old.append(make_record(old, call(invocation(command), Status.OK, ref)))
        for record in old:
            self.assertNotIn(b'"fields"', encode_record(record))
        self.ledger = MemoryLedger(parse_ledger(b"".join(encode_record(r) for r in old)))
        self.assertEqual(self.ledger.stored, old)
        self.assertEqual(self.peek(), {"state": "active", "fields": {}, "ids": ["V-1"]})
        verified = self.cli("audit", "verify")
        self.assertEqual((verified.code, verified.envelope["status"]), (0, "ok"))

    def test_a_file_ledger_with_fields_reads_back_and_verifies(self) -> None:
        self.cli("propose", "T", "--check", "c")
        data = b"".join(encode_record(r) for r in self.ledger.stored)
        self.assertIn(b'"fields":{"check":"c","title":"T"}', data)
        again = parse_ledger(data)
        self.assertEqual(again, self.ledger.stored)
        self.assertEqual(verify(again), Sound())

    def test_a_ledger_with_a_field_that_is_not_a_scalar_cannot_be_read(self) -> None:
        self.cli("propose", "T", "--check", "c")
        raw = json.loads(encode_record(self.ledger.stored[0]))
        raw["transition"]["fields"]["check"] = ["a"]
        with self.assertRaises(LedgerBroken):
            parse_ledger((json.dumps(raw) + "\n").encode())


class SampleAppsTest(unittest.TestCase):
    """The sample apps keep what their H1 readers need."""

    def setUp(self) -> None:
        self.ledger = MemoryLedger()

    def run_as(self, actor: Actor, app: str, name: str, *args: str, **options: str) -> None:
        runtime = make_test_runtime(actor=actor, ledger=self.ledger)
        with use_app(app, runtime=runtime):
            outcome = run_command(name, *args, **options)
        self.assertIsInstance(outcome.result, AppliedRun, outcome.result)

    def test_viewpoint_keeps_title_and_check_on_propose_and_check_on_revise(self) -> None:
        self.run_as(AI, "viewpoint", "propose", "Errors documented", check="first")
        self.run_as(HUMAN, "viewpoint", "adopt", "V-1", reason="fine")
        self.run_as(AI, "viewpoint", "revise", "V-1", check="second")
        self.assertEqual(
            [s.ref.fields.as_dict() for s in applied(self.ledger.stored)],
            [{"check": "first", "title": "Errors documented"}, {}, {"check": "second"}],
        )
        (subject,) = project(self.ledger.stored)
        self.assertEqual((subject.id, subject.state), ("V-1", "revising"))
        self.assertEqual(
            subject.last_kept.as_dict(), {"title": "Errors documented", "check": "second"}
        )

    def test_plan_keeps_the_title_of_a_new_plan(self) -> None:
        self.run_as(AI, "plan", "new", "Write the docs")
        (subject,) = project(self.ledger.stored)
        self.assertEqual(subject.last_kept.as_dict(), {"title": "Write the docs"})


if __name__ == "__main__":
    unittest.main()
