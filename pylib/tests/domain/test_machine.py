import unittest

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import (
    Machine,
    Transition,
    allowed,
    fold,
    judge,
    next_steps,
    subjects,
)
from agentapp.domain.outcome import Status
from agentapp.domain.refusal import RefusalReason
from tests.domain.samples import AI, HAPPY, HUMAN, PLAN, chain


class JudgeTest(unittest.TestCase):
    def test_r1_allows_when_state_and_actor_fit(self) -> None:
        self.assertTrue(judge(PLAN, "draft", "propose", AI).allowed)
        self.assertTrue(judge(PLAN, "proposed", "approve", HUMAN).allowed)

    def test_r1_creating_transition_needs_no_state(self) -> None:
        self.assertTrue(judge(PLAN, None, "new", AI).allowed)
        verdict = judge(PLAN, "draft", "new", AI)
        self.assertEqual(verdict.reason, RefusalReason.STATE_DIFFERS)

    def test_r1_refuses_when_state_differs(self) -> None:
        verdict = judge(PLAN, "draft", "approve", HUMAN)
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.reason, RefusalReason.STATE_DIFFERS)

    def test_r1_refuses_ai_for_human_only_transition(self) -> None:
        verdict = judge(PLAN, "proposed", "approve", AI)
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.reason, RefusalReason.NEEDS_HUMAN)

    def test_r1_refuses_unknown_transition(self) -> None:
        verdict = judge(PLAN, "draft", "nope", AI)
        self.assertEqual(verdict.reason, RefusalReason.UNKNOWN_TRANSITION)


class FoldTest(unittest.TestCase):
    def test_r2_state_is_folded_from_records(self) -> None:
        records = chain(*HAPPY)
        self.assertEqual(fold(records, "P-1"), "approved")
        self.assertEqual(fold(records[:2], "P-1"), "proposed")

    def test_r2_same_records_always_give_same_state(self) -> None:
        self.assertEqual(fold(chain(*HAPPY), "P-1"), fold(chain(*HAPPY), "P-1"))

    def test_r2_unknown_subject_has_no_state(self) -> None:
        self.assertIsNone(fold(chain(*HAPPY), "P-2"))
        self.assertIsNone(fold([], "P-1"))

    def test_r2_refused_records_do_not_move_state(self) -> None:
        records = chain(*HAPPY[:2], ("approve", "proposed", "approved", Status.REFUSED))
        self.assertEqual(fold(records, "P-1"), "proposed")

    def test_r2_subjects_are_those_with_an_applied_transition(self) -> None:
        self.assertEqual(subjects(chain(*HAPPY)), ("P-1",))
        self.assertEqual(subjects([]), ())


class AllowedTest(unittest.TestCase):
    def test_r3_lists_transitions_out_of_state_with_flags(self) -> None:
        entries = {e.transition.name: e for e in allowed(PLAN, "proposed", AI)}
        self.assertEqual(set(entries), {"approve", "reject"})
        self.assertFalse(entries["approve"].allowed)
        self.assertEqual(entries["approve"].reason, RefusalReason.NEEDS_HUMAN)

    def test_r3_human_is_allowed_the_same_steps(self) -> None:
        entries = allowed(PLAN, "proposed", HUMAN)
        self.assertTrue(all(e.allowed and e.reason is None for e in entries))

    def test_r3_unreachable_transitions_carry_state_reason(self) -> None:
        entries = {
            e.transition.name: e
            for e in allowed(PLAN, "draft", AI, include_unreachable=True)
        }
        self.assertEqual(entries["done"].reason, RefusalReason.STATE_DIFFERS)
        self.assertTrue(entries["propose"].allowed)

    def test_r3_no_state_offers_creating_transitions(self) -> None:
        names = [e.transition.name for e in allowed(PLAN, None, AI)]
        self.assertEqual(names, ["new"])


class NextStepsTest(unittest.TestCase):
    def test_r10_next_steps_come_from_state_via_allowed(self) -> None:
        steps = next_steps(PLAN, "proposed", AI, "P-1")
        by_name = {s.transition: s for s in steps}
        self.assertEqual(by_name["approve"].subject, "P-1")
        self.assertFalse(by_name["approve"].allowed)
        self.assertTrue(by_name["approve"].needs_human)
        self.assertEqual(by_name["approve"].reason, RefusalReason.NEEDS_HUMAN)
        self.assertEqual(by_name["approve"].effect, "proposed -> approved")

    def test_r10_steps_that_create_a_subject_carry_none(self) -> None:
        (step,) = next_steps(PLAN, None, AI, None)
        self.assertEqual((step.transition, step.subject, step.allowed), ("new", None, True))

    def test_r1_an_ai_only_step_refused_to_a_human_does_not_say_it_needs_a_human(self) -> None:
        machine = Machine(("a", "b"), (
            Transition("make", (), "a", frozenset({ActorKind.AI})),
            Transition("check", ("a",), "b", frozenset({ActorKind.AI})),
        ))
        verdict = judge(machine, "a", "check", HUMAN)
        self.assertEqual(verdict.reason, RefusalReason.ACTOR_KIND)
        self.assertNotIn("human decision", verdict.message)
        self.assertIn("for ai", verdict.message)
        (step,) = next_steps(machine, "a", HUMAN, "S-1")
        self.assertEqual((step.allowed, step.needs_human), (False, False))
        self.assertEqual(step.reason, RefusalReason.ACTOR_KIND)
        self.assertFalse(machine.transitions[1].human_only)
        self.assertTrue(PLAN.find("approve").human_only)  # type: ignore[union-attr]

    def test_r10_allowed_step_has_no_reason_and_needs_no_human(self) -> None:
        steps = next_steps(PLAN, "approved", AI, "P-1")
        self.assertEqual([(s.transition, s.allowed, s.needs_human, s.reason) for s in steps],
                         [("start", True, False, None)])


if __name__ == "__main__":
    unittest.main()
