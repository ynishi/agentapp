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
from agentapp.domain.machine import Numbered
from agentapp.domain.outcome import Status
from agentapp.domain.record import CallEntry, Unapplied, applied, stored
from tests.runapps import MACHINE_PY, RunAppCase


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

    def test_a_creating_transition_without_one_leaves_the_subject_to_the_framework(self) -> None:
        change = self.change("spawn")
        self.assertIsInstance(change, Creates)
        self.assertEqual(change.transition.name, "new")
        self.assertEqual(change.ids, Numbered("S"))  # type: ignore[union-attr]

    def test_an_empty_subject_id_leaves_a_new_subject_to_the_framework(self) -> None:
        """An empty id names no subject, so a subject '' is never created (or re-created)."""
        self.add_command("mint", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='new', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('--plan-id', dest='plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {'subject': self.ai.subject}\n"
        ))
        change = self.change("mint", "--plan-id", "")
        self.assertIsInstance(change, Creates)
        self.assertEqual(change.ids, Numbered("S"))  # type: ignore[union-attr]
        self.assertEqual(self.cli("mint", "--plan-id", "").envelope["status"], "ok")
        self.assertEqual(self.cli("mint", "--plan-id", "").envelope["status"], "ok")
        self.assertEqual(self.cli("new", "").envelope["status"], "ok")
        subjects = [s.ref.subject for s in applied(self.ledger.stored)]
        self.assertEqual(subjects, ["S-1", "S-2", "S-3"])

    def given_ids_machine(self) -> None:
        """Make the app's machine one that never numbers a new subject (``GivenIds``)."""
        given = MACHINE_PY.replace('    ids=Numbered("S"),\n', "")
        self.assertNotEqual(given, MACHINE_PY)
        (self.root / self.package / "machine.py").write_text(given)

    def test_a_creating_command_with_an_empty_id_asks_the_caller_when_the_machine_gives_no_ids(
        self,
    ) -> None:
        """With ``GivenIds`` an empty id has nothing to fall back on: the caller is told to give one."""
        self.given_ids_machine()
        envelope = self.cli("new", "").envelope
        self.assertEqual(envelope["status"], "unusable")
        self.assertIn("needs the id of the subject", envelope["error"]["what"])
        self.assertIn("an id that no subject has yet", envelope["error"]["fix"])
        self.assertEqual(envelope["next"], [])
        self.assertEqual(self.cli("new", "P-1").envelope["status"], "ok")
        self.assertEqual([s.ref.subject for s in applied(self.ledger.stored)], ["P-1"])

    def test_the_line_shown_for_a_creating_command_asks_for_its_id_when_the_machine_gives_no_ids(
        self,
    ) -> None:
        """``mint`` takes its id from an optional flag; with ``GivenIds`` the line shown must carry it."""
        self.given_ids_machine()
        self.add_command("mint", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='new', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('--plan-id', dest='plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {}\n"
        ))
        new = self.cli("status").envelope["data"]["new"]
        mint = next(step for step in new if step["argv"][0] == "mint")
        self.assertEqual(mint["argv"], ["mint", "--plan-id", {"slot": "plan_id"}])

    def test_a_creating_command_with_no_id_argument_is_unusable_when_the_machine_gives_no_ids(
        self,
    ) -> None:
        """Nothing could ever give ``spawn`` an id, so discovery refuses it: it never runs."""
        self.given_ids_machine()
        handled = len(self.calls)
        envelope = self.cli("spawn").envelope
        self.assertEqual(envelope["status"], "unusable")
        self.assertEqual(
            envelope["error"]["what"], "command 'spawn' creates a subject but nothing gives its id"
        )
        self.assertIn("ids=Numbered(<prefix>)", envelope["error"]["fix"])
        self.assertEqual((envelope["next"], len(self.calls)), ([], handled))
        self.assertEqual(applied(self.ledger.stored), ())
        self.assertIn("(unusable: command 'spawn' creates", self.cli("--help").out)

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

    def test_a_failed_creating_run_with_an_id_of_the_frameworks_offers_no_next_steps(self) -> None:
        """The id was not named by the caller and nothing was created, so no steps are for it."""
        self.add_command("spawnfail", (
            "from agentapp.management.base import BaseCommand, CommandError, for_ai\n"
            "@for_ai(transition='new')\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        raise CommandError('nope')\n"
        ))
        envelope = self.cli("spawnfail").envelope
        self.assertEqual((envelope["status"], envelope["next"]), ("failed", []))
        self.assertEqual(applied(self.ledger.stored), ())

    def test_self_ai_subject_is_the_given_id_of_a_move_and_an_error_for_a_plain_command(self) -> None:
        self.add_command("whom", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='propose', subject='plan_id')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('plan_id')\n"
            "    def handle(self, *args, **options):\n"
            "        return {'subject': self.ai.subject, 'state': self.ai.state}\n"
        ))
        self.add_command("alone", (
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        return {'subject': self.ai.subject}\n"
        ))
        self.cli("new", "P-1")
        moved = self.cli("whom", "P-1").envelope
        self.assertEqual(moved["data"], {"subject": "P-1", "state": "draft"})
        alone = self.cli("alone").envelope
        self.assertEqual(alone["status"], "unusable")
        self.assertIn("RuntimeError", alone["error"]["why"])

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
