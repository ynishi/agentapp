import unittest

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import (
    Machine,
    Step,
    Transition,
    allowed,
    fold,
    judge,
    next_steps,
    project,
    subjects,
    work_order,
)
from agentapp.domain.outcome import Status
from agentapp.domain.record import Fields, Record, RecordKind, TransitionRef, make_record
from agentapp.domain.refusal import RefusalReason
from tests.domain.samples import AI, HAPPY, HUMAN, PLAN, chain, invocation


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


def history(*steps: tuple[str, str, str, Status, dict[str, object]]) -> list[Record]:
    """A chain from (subject, command, to_state, status, fields) steps.

    Every record names its transition, whatever its status, so that what keeps
    a refused one out of the projection is ``applied``, not a missing name.
    """
    records: list[Record] = []
    for subject, command, to_state, status, fields in steps:
        ref = TransitionRef(subject, command, None, to_state, Fields.of(fields))
        records.append(make_record(records, RecordKind.CALL, invocation(command), status, ref))
    return records


OK = Status.OK


class ProjectTest(unittest.TestCase):
    def test_the_state_is_the_last_to_state_and_a_field_is_the_last_value_kept(self) -> None:
        records = history(
            ("V-1", "propose", "proposed", OK, {"title": "T", "check": "c1"}),
            ("V-1", "adopt", "active", OK, {}),
            ("V-1", "revise", "proposed", OK, {"check": "c2"}),
        )
        (subject,) = project(records)
        self.assertEqual((subject.id, subject.state), ("V-1", "proposed"))
        self.assertEqual(subject.last_kept.as_dict(), {"title": "T", "check": "c2"})

    def test_a_record_that_applied_nothing_is_not_read(self) -> None:
        records = history(
            ("V-1", "propose", "proposed", OK, {"check": "c1"}),
            ("V-1", "revise", "proposed", Status.REFUSED, {"check": "ignored"}),
            ("V-1", "revise", "proposed", Status.FAILED, {"check": "ignored"}),
        )
        (subject,) = project(records)
        self.assertEqual(subject.last_kept.as_dict(), {"check": "c1"})

    def test_a_call_without_a_transition_is_not_read(self) -> None:
        records = [make_record([], RecordKind.CALL, invocation("hello"), Status.OK)]
        self.assertEqual(project(records), ())

    def test_subjects_come_in_the_order_they_first_appear(self) -> None:
        records = history(
            ("V-2", "propose", "proposed", OK, {}),
            ("V-1", "propose", "proposed", OK, {}),
            ("V-2", "adopt", "active", OK, {}),
        )
        self.assertEqual([(s.id, s.state) for s in project(records)],
                         [("V-2", "active"), ("V-1", "proposed")])

    def test_subjects_do_not_share_fields(self) -> None:
        records = history(
            ("V-1", "propose", "proposed", OK, {"title": "one"}),
            ("V-2", "propose", "proposed", OK, {"title": "two"}),
        )
        self.assertEqual([s.last_kept.get("title") for s in project(records)], ["one", "two"])

    def test_fold_and_subjects_agree_with_project(self) -> None:
        records = history(
            ("V-2", "propose", "proposed", OK, {"title": "x"}),
            ("V-1", "propose", "proposed", OK, {}),
            ("V-2", "adopt", "active", OK, {}),
            ("V-1", "adopt", "active", Status.REFUSED, {}),
        )
        projected = project(records)
        self.assertEqual(subjects(records), tuple(s.id for s in projected))
        for subject in projected:
            self.assertEqual(fold(records, subject.id), subject.state)
        self.assertIsNone(fold(records, "V-3"))
        self.assertEqual(project([]), ())

    def test_records_may_be_given_as_any_iterable(self) -> None:
        records = history(("V-1", "propose", "proposed", OK, {"title": "x"}))
        self.assertEqual(project(iter(records)), project(records))
        self.assertEqual(subjects(iter(records)), ("V-1",))
        self.assertEqual(fold(iter(records), "V-1"), "proposed")


class StepsTest(unittest.TestCase):
    def records(self) -> list[Record]:
        records: list[Record] = []
        for status, ref in (
            (OK, TransitionRef("V-1", "propose", None, "proposed", Fields.of({"title": "T", "check": "c1"}))),
            (OK, TransitionRef("V-2", "propose", None, "proposed", Fields.of({"title": "U"}))),
            (Status.REFUSED, TransitionRef("V-1", "adopt", "proposed", "active")),
            (OK, TransitionRef("V-1", "adopt", "proposed", "active")),
            (OK, TransitionRef("V-1", "revise", "active", "revising", Fields.of({"check": "c2"}))),
            (Status.FAILED, TransitionRef("V-1", "retire", "revising", "retired")),
        ):
            records.append(make_record(records, RecordKind.CALL, invocation(ref.transition), status, ref))
        return records

    def test_a_subject_stacks_only_its_applied_transitions_in_order(self) -> None:
        one, two = project(self.records())
        self.assertEqual(
            one.steps,
            (
                Step("propose", None, "proposed", Fields.of({"title": "T", "check": "c1"})),
                Step("adopt", "proposed", "active", Fields()),
                Step("revise", "active", "revising", Fields.of({"check": "c2"})),
            ),
        )
        self.assertEqual(one.state, "revising")
        self.assertEqual(two.steps, (Step("propose", None, "proposed", Fields.of({"title": "U"})),))

    def test_last_kept_is_the_last_value_each_field_was_kept_with(self) -> None:
        one, two = project(self.records())
        self.assertEqual(one.last_kept.as_dict(), {"title": "T", "check": "c2"})
        self.assertEqual(two.last_kept.as_dict(), {"title": "U"})

    def test_a_subject_whose_steps_kept_nothing_has_no_last_kept(self) -> None:
        (subject,) = project(history(("V-1", "propose", "proposed", OK, {})))
        self.assertEqual(subject.last_kept, Fields())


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


class WorkOrderTest(unittest.TestCase):
    def test_states_and_transitions_come_in_the_order_work_meets_them(self) -> None:
        states, transitions = work_order(PLAN)
        self.assertEqual(states, ("draft", "proposed", "approved", "doing", "done"))
        self.assertEqual(
            [t.name for t in transitions],
            ["new", "propose", "approve", "reject", "start", "done"],
        )

    def test_what_cannot_be_reached_comes_last_in_declaration_order(self) -> None:
        machine = Machine(("x", "a", "lost"), (
            Transition("sleep", ("lost",), "x", frozenset({ActorKind.AI})),
            Transition("make", (), "a", frozenset({ActorKind.AI})),
        ))
        states, transitions = work_order(machine)
        self.assertEqual(states, ("a", "x", "lost"))
        self.assertEqual([t.name for t in transitions], ["make", "sleep"])

    def test_a_machine_with_no_transitions_has_only_its_states(self) -> None:
        self.assertEqual(work_order(Machine((), ())), ((), ()))
        self.assertEqual(work_order(Machine(("a",), ())), (("a",), ()))


if __name__ == "__main__":
    unittest.main()
