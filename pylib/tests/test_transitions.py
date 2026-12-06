"""V-3: an ai actor is refused a human-only transition and told the next step.

Also: what a call that is tied to a transition changes is decided where the
call is built, and what happens when that cannot be decided.
"""

import unittest

from agentapp import management
from agentapp.app.run import (
    Change,
    Changing,
    Creates,
    CreatesNamed,
    LedgerUse,
    Moves,
    Plain,
    Unresolved,
)
from agentapp.domain.outcome import Status
from agentapp.domain.record import CallEntry, Unapplied, applied, stored
from tests.runapps import RunAppCase


class RefusalTest(RunAppCase):
    def reach_proposed(self) -> None:
        self.cli("new", "P-1")
        self.cli("propose", "P-1")

    def test_an_ai_actor_is_refused_a_human_only_transition(self) -> None:
        self.reach_proposed()
        handled = len(self.calls)
        result = self.cli("approve", "P-1")
        envelope = result.envelope
        self.assertEqual((result.code, envelope["status"]), (1, "refused"))
        self.assertEqual(len(self.calls), handled)  # handle() did not run
        self.assertIsNone(envelope["state"])
        self.assertIn("human", envelope["error"]["why"])
        self.assertIn("do not claim a different actor", envelope["error"]["dont"])

    def test_the_output_names_who_may_take_each_next_step(self) -> None:
        self.reach_proposed()
        steps = {s["transition"]: s for s in self.cli("approve", "P-1").envelope["next"]}
        self.assertEqual(list(steps), ["approve"])
        self.assertFalse(steps["approve"]["allowed"])
        self.assertEqual(steps["approve"]["needs"], "human")
        self.assertEqual(steps["approve"]["command"], "approve P-1")

    def test_the_refused_run_is_in_the_ledger_with_no_transition(self) -> None:
        self.reach_proposed()
        envelope = self.cli("approve", "P-1").envelope
        record = self.ledger.stored[-1]
        self.assertEqual((record.seq, envelope["record"]), (3, 3))
        self.assertEqual(
            record.entry, CallEntry(record.entry.invocation, Unapplied(Status.REFUSED))  # type: ignore[union-attr]
        )
        self.assertEqual(stored(record).invocation.args, ("P-1",))

    def test_a_human_actor_passes_and_the_state_moves(self) -> None:
        self.reach_proposed()
        result = self.cli("approve", "P-1", runtime=self.as_human())
        self.assertEqual((result.code, result.envelope["status"]), (0, "ok"))
        self.assertEqual(result.envelope["state"]["to"], "approved")
        (step,) = applied(self.ledger.stored[-1:])
        self.assertEqual(step.ref.to_state, "approved")
        self.assertEqual(result.envelope["next"], [])  # nothing leaves "approved"

    def test_a_step_out_of_order_is_refused_for_the_state_not_the_actor(self) -> None:
        self.cli("new", "P-1")
        result = self.cli("approve", "P-1", runtime=self.as_human())
        self.assertEqual(result.envelope["status"], "refused")
        self.assertIn("draft", result.envelope["error"]["why"])
        steps = result.envelope["next"]
        self.assertEqual([(s["command"], s["allowed"]) for s in steps], [("propose P-1", True)])

    def test_next_steps_after_a_success_come_from_the_new_state(self) -> None:
        envelope = self.cli("new", "P-1").envelope
        self.assertEqual(envelope["state"], {"subject": "P-1", "from": None, "to": "draft"})
        step = envelope["next"][0]
        self.assertEqual(
            (step["command"], step["allowed"], step["effect"]),
            ("propose P-1", True, "draft -> proposed"),
        )

    def test_a_command_tied_to_a_transition_the_machine_lacks_is_unusable(self) -> None:
        self.add_command("ghost", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='ghost', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {}\n"
        ))
        result = self.cli("ghost", "P-1")
        self.assertEqual(result.envelope["status"], "unusable")
        self.assertEqual(
            result.envelope["error"]["what"],
            "'ghost' is tied to the transition 'ghost', which the machine lacks",
        )
        self.assertEqual(len(self.ledger.stored), 1)
        self.assertEqual(stored(self.ledger.stored[-1]).status, Status.UNUSABLE.value)

    def test_a_command_tied_to_a_transition_the_machine_lacks_offers_no_next_steps(self) -> None:
        """The one declared wire change of resolving the transition where the call is built.

        The call never had a transition to run, so it carries no subject either,
        and no steps are offered for the subject it was given.
        """
        self.cli("new", "P-1")
        self.add_command("ghost", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='ghost', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {}\n"
        ))
        envelope = self.cli("ghost", "P-1").envelope
        self.assertEqual((envelope["status"], envelope["next"]), ("unusable", []))

    def test_a_transition_the_machine_lacks_is_reported_before_a_value_that_cannot_be_kept(
        self,
    ) -> None:
        self.add_command("ghost", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='ghost', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('plan_id')\n"
            "        parser.add_argument('--weight', type=float, required=True)\n"
            "    def handle(self, *args, **options):\n"
            "        return {}\n"
        ))
        envelope = self.cli("ghost", "P-1", "--weight", "nan").envelope
        self.assertEqual(envelope["status"], "unusable")
        self.assertEqual(
            envelope["error"]["what"],
            "'ghost' is tied to the transition 'ghost', which the machine lacks",
        )
        self.assertEqual(len(self.ledger.stored), 1)

    def test_a_command_that_moves_a_subject_but_names_none_is_unusable(self) -> None:
        self.add_command("stray", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='propose')\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        return {}\n"
        ))
        handled = len(self.calls)
        envelope = self.cli("stray").envelope
        self.assertEqual(envelope["status"], "unusable")
        self.assertEqual(envelope["error"]["what"], "'stray' changes 'propose' but names no subject")
        self.assertEqual((envelope["next"], len(self.calls)), ([], handled))
        self.assertEqual(stored(self.ledger.stored[-1]).status, Status.UNUSABLE.value)


class CallBodyTest(RunAppCase):
    """What a call does is decided once, where it is built: ``run`` only matches on it."""

    def body(self, *words: str) -> Unresolved | Plain | Changing:
        binding = management._binding(self.package, None, self.runtime, None, None)
        rest = list(words[1:])
        prepared = management._prepare(
            binding, words[0], tuple(rest), management._cli_parser(rest), None, None, False
        )
        assert prepared.call is not None
        return prepared.call.body

    def change(self, *words: str) -> Change:
        body = self.body(*words)
        assert isinstance(body, Changing), body
        return body.change

    def test_a_creating_transition_with_a_subject_argument_creates_a_named_subject(self) -> None:
        change = self.change("new", "P-1")
        self.assertIsInstance(change, CreatesNamed)
        self.assertEqual((change.transition.name, change.subject), ("new", "P-1"))  # type: ignore[union-attr]

    def test_a_creating_transition_without_one_leaves_the_subject_to_the_command(self) -> None:
        change = self.change("spawn")
        self.assertIsInstance(change, Creates)
        self.assertEqual(change.transition.name, "new")

    def test_an_empty_subject_id_leaves_a_new_subject_to_the_command(self) -> None:
        """An empty id names no subject, so a subject '' is never created (or re-created)."""
        self.add_command("mint", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='new', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('--plan-id', dest='plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {'subject': options['plan_id'] or 'M-1'}\n"
        ))
        self.assertIsInstance(self.change("mint", "--plan-id", ""), Creates)
        self.assertEqual(self.cli("mint", "--plan-id", "").envelope["status"], "ok")
        self.assertEqual(self.cli("mint", "--plan-id", "").envelope["status"], "unusable")
        self.assertEqual(self.cli("new", "").envelope["status"], "unusable")
        subjects = [s.ref.subject for s in applied(self.ledger.stored)]
        self.assertEqual(subjects, ["M-1"])

    def test_an_empty_or_missing_id_for_an_existing_subject_asks_for_the_id(self) -> None:
        """A moving command given no id names no subject: the caller is told to give one."""
        self.add_command("nudge", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='propose', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('--plan-id', dest='plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {}\n"
        ))
        self.cli("new", "P-1")
        for words in (("nudge", "--plan-id", ""), ("nudge",), ("propose", "")):
            with self.subTest(words):
                envelope = self.cli(*words).envelope
                self.assertEqual(envelope["status"], "unusable")
                self.assertIn("needs the id of the subject", envelope["error"]["what"])
                self.assertIn("plan_id", envelope["error"]["fix"])
                self.assertEqual(envelope["next"], [])
        self.assertIn("--plan-id", self.cli("nudge").envelope["error"]["fix"])
        moved = [s.ref.subject for s in applied(self.ledger.stored)]
        self.assertEqual(moved, ["P-1"])

    def test_a_list_given_from_code_for_the_subject_is_not_taken_as_an_id(self) -> None:
        """Discovery cannot see a keyword from code: a list there names no subject."""
        self.add_command("nudge", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='propose', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('--plan-id', dest='plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {}\n"
        ))
        self.cli("new", "P-1")
        with management.use_app(self.package, runtime=self.runtime):
            outcome = management.run_command("nudge", plan_id=["P-1"])
        self.assertEqual(outcome.status, Status.UNUSABLE)
        self.assertIn("one id", outcome.result.error.what)  # type: ignore[union-attr]
        moved = [s.ref.subject for s in applied(self.ledger.stored)]
        self.assertEqual(moved, ["P-1"])

    def test_a_transition_of_an_existing_subject_moves_it(self) -> None:
        change = self.change("propose", "P-1")
        self.assertIsInstance(change, Moves)
        self.assertEqual((change.transition.name, change.subject), ("propose", "P-1"))  # type: ignore[union-attr]

    def test_a_command_with_no_transition_is_plain_on_a_sound_ledger(self) -> None:
        for name in ("hello", "returns_dict_marked"):  # unmarked, and marked with no transition
            with self.subTest(name=name):
                body = self.body(name)
                self.assertIsInstance(body, Plain)
                self.assertIs(body.ledger, LedgerUse.SOUND)  # type: ignore[union-attr]

    def test_built_ins_pick_how_they_use_the_ledger(self) -> None:
        for words, use in (
            (("init",), LedgerUse.CREATE),
            (("audit", "verify"), LedgerUse.RAW),
            (("audit", "log"), LedgerUse.SOUND),
            (("status",), LedgerUse.SOUND),
        ):
            with self.subTest(words=words):
                body = self.body(*words)
                self.assertIsInstance(body, Plain)
                self.assertIs(body.ledger, use)  # type: ignore[union-attr]

    def test_an_unknown_command_is_unresolved(self) -> None:
        body = self.body("nosuch")
        self.assertIsInstance(body, Unresolved)
        self.assertEqual(body.problem.what, "unknown command 'nosuch'")  # type: ignore[union-attr]


if __name__ == "__main__":
    unittest.main()
