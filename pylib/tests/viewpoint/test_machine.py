import unittest

from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.machine import Transition, judge
from agentapp.domain.refusal import Allowed, NeedsHuman, StateDiffers
from viewpoint.machine import MACHINE

AI = Actor(ActorKind.AI, "bot")
HUMAN = Actor(ActorKind.HUMAN, "alice")


def transition(name: str) -> Transition:
    found = MACHINE.find(name)
    assert found is not None
    return found


class ViewpointMachineTest(unittest.TestCase):
    def test_an_ai_revises_an_active_viewpoint_into_revising(self) -> None:
        self.assertEqual(judge(MACHINE, "active", transition("revise"), AI), Allowed())
        self.assertEqual(transition("revise").to_state, "revising")

    def test_an_ai_cannot_revise_what_is_not_active(self) -> None:
        for state in ("proposed", "revising", "rejected", "retired"):
            verdict = judge(MACHINE, state, transition("revise"), AI)
            self.assertIsInstance(verdict, StateDiffers, state)

    def test_adopt_decline_and_retire_from_revising_need_a_human(self) -> None:
        for name in ("adopt", "decline", "retire"):
            refused = judge(MACHINE, "revising", transition(name), AI)
            self.assertIsInstance(refused, NeedsHuman, name)
            self.assertEqual(judge(MACHINE, "revising", transition(name), HUMAN), Allowed(), name)

    def test_where_each_transition_leads(self) -> None:
        self.assertEqual(
            {t.name: (t.from_states, t.to_state) for t in MACHINE.transitions},
            {
                "propose": ((), "proposed"),
                "adopt": (("proposed", "revising"), "active"),
                "reject": (("proposed",), "rejected"),
                "revise": (("active",), "revising"),
                "decline": (("revising",), "active"),
                "retire": (("active", "revising"), "retired"),
            },
        )

    def test_an_ai_can_no_longer_take_a_viewpoint_out_of_force(self) -> None:
        for name in ("adopt", "reject", "decline", "retire"):
            self.assertTrue(MACHINE.find(name).human_only, name)  # type: ignore[union-attr]
        self.assertFalse(MACHINE.find("propose").human_only)  # type: ignore[union-attr]
        self.assertFalse(MACHINE.find("revise").human_only)  # type: ignore[union-attr]


if __name__ == "__main__":
    unittest.main()
