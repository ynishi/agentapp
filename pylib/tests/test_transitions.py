"""V-3: an ai actor is refused a human-only transition and told the next step."""

import unittest

from agentapp.domain.outcome import Status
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
        self.assertEqual((record.status, record.transition), (Status.REFUSED, None))
        self.assertEqual(record.invocation.args, ("P-1",))

    def test_a_human_actor_passes_and_the_state_moves(self) -> None:
        self.reach_proposed()
        result = self.cli("approve", "P-1", runtime=self.as_human())
        self.assertEqual((result.code, result.envelope["status"]), (0, "ok"))
        self.assertEqual(result.envelope["state"]["to"], "approved")
        self.assertEqual(self.ledger.stored[-1].transition.to_state, "approved")  # type: ignore[union-attr]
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
        self.assertEqual(len(self.ledger.stored), 1)


if __name__ == "__main__":
    unittest.main()
