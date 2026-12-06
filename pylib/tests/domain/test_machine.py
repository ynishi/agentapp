import unittest

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import (
    GivenIds,
    Machine,
    Numbered,
    Step,
    Transition,
    _verdict,
    allowed,
    fold,
    judge,
    next_steps,
    project,
    work_order,
)
from agentapp.domain.outcome import Status
from agentapp.domain.record import Fields, Record, TransitionRef, make_record
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor, StateDiffers
from tests.domain.samples import AI, HAPPY, HUMAN, PLAN, call, chain, invocation


HUMAN_KIND = frozenset({ActorKind.HUMAN})


def transition(machine: Machine, name: str) -> Transition:
    found = machine.find(name)
    assert found is not None
    return found


class JudgeTest(unittest.TestCase):
    def test_r1_allows_when_state_and_actor_fit(self) -> None:
        self.assertEqual(judge("draft", transition(PLAN, "propose"), AI), Allowed())
        self.assertEqual(judge("proposed", transition(PLAN, "approve"), HUMAN), Allowed())

    def test_r1_creating_transition_needs_no_state(self) -> None:
        self.assertEqual(judge(None, transition(PLAN, "new"), AI), Allowed())
        verdict = judge("draft", transition(PLAN, "new"), AI)
        self.assertEqual(verdict, StateDiffers("state is 'draft', needs a new subject"))

    def test_r1_refuses_when_state_differs(self) -> None:
        verdict = judge("draft", transition(PLAN, "approve"), HUMAN)
        self.assertEqual(verdict, StateDiffers("state is 'draft', needs proposed"))

    def test_r1_refuses_ai_for_human_only_transition(self) -> None:
        verdict = judge("proposed", transition(PLAN, "approve"), AI)
        self.assertEqual(verdict, NeedsHuman("'approve' needs a human decision"))


class MachineIdsTest(unittest.TestCase):
    def test_a_machine_gives_new_subjects_no_ids_unless_it_declares_a_prefix(self) -> None:
        self.assertEqual(Machine(("a",), ()).ids, GivenIds())
        self.assertEqual(Machine(("a",), (), ids=Numbered("P")).ids, Numbered("P"))
        self.assertEqual(Numbered("P").prefix, "P")

    def test_an_empty_prefix_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            Numbered("")

    def test_ids_that_are_neither_numbered_nor_given_are_refused(self) -> None:
        with self.assertRaises(TypeError):
            Machine(("a",), (), ids="P")  # type: ignore[arg-type]


class TransitionKeepsTest(unittest.TestCase):
    def test_a_transition_keeps_nothing_unless_it_names_what(self) -> None:
        self.assertEqual(Transition("go", (), "a", HUMAN_KIND).keeps, ())
        self.assertEqual(
            Transition("go", (), "a", HUMAN_KIND, keeps=("title", "check")).keeps,
            ("title", "check"),
        )

    def test_keeps_given_as_a_str_is_refused(self) -> None:
        with self.assertRaises(TypeError):
            Transition("go", (), "a", HUMAN_KIND, keeps="title")  # type: ignore[arg-type]

    def test_a_name_that_is_not_a_str_is_refused(self) -> None:
        with self.assertRaises(TypeError):
            Transition("go", (), "a", HUMAN_KIND, keeps=("title", 1))  # type: ignore[arg-type]

    def test_a_name_kept_twice_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            Transition("go", (), "a", HUMAN_KIND, keeps=("title", "check", "title"))

    def test_keeps_given_as_a_list_is_held_as_a_tuple(self) -> None:
        listed = Transition("go", (), "a", HUMAN_KIND, keeps=["title"])  # type: ignore[arg-type]
        self.assertEqual(listed, Transition("go", (), "a", HUMAN_KIND, keeps=("title",)))
        hash(listed)

    def test_a_machine_that_names_a_transition_twice_is_refused(self) -> None:
        first = Transition("go", (), "a", HUMAN_KIND, keeps=("title",))
        second = Transition("go", (), "a", HUMAN_KIND, keeps=("title", "check"))
        with self.assertRaises(ValueError):
            Machine(("a",), (first, second))


class VerdictTest(unittest.TestCase):
    """``_verdict`` is the one entry: four variants, and ``human_only`` decides which refusal."""

    def machine(self) -> Machine:
        return Machine(("a", "b"), (
            Transition("make", (), "a", frozenset({ActorKind.AI})),
            Transition("check", ("a",), "b", frozenset({ActorKind.AI})),
            Transition("decide", ("a",), "b", frozenset({ActorKind.HUMAN})),
            Transition("either", ("a",), "b", frozenset({ActorKind.AI, ActorKind.HUMAN})),
        ))

    def test_the_four_variants(self) -> None:
        machine = self.machine()
        self.assertEqual(_verdict(transition(machine, "check"), "a", AI), Allowed())
        self.assertEqual(
            _verdict(transition(machine, "check"), "b", AI),
            StateDiffers("state is 'b', needs a"),
        )
        self.assertEqual(
            _verdict(transition(machine, "decide"), "a", AI),
            NeedsHuman("'decide' needs a human decision"),
        )
        self.assertEqual(
            _verdict(transition(machine, "check"), "a", HUMAN),
            NotForActor("'check' is for ai, not human"),
        )

    def test_the_state_is_judged_before_the_actor(self) -> None:
        machine = self.machine()
        self.assertIsInstance(_verdict(transition(machine, "decide"), "b", AI), StateDiffers)
        self.assertIsInstance(_verdict(transition(machine, "check"), None, HUMAN), StateDiffers)

    def test_human_only_decides_a_human_step_from_an_open_one(self) -> None:
        machine = self.machine()
        self.assertTrue(transition(machine, "decide").human_only)
        self.assertFalse(transition(machine, "either").human_only)
        self.assertEqual(_verdict(transition(machine, "either"), "a", AI), Allowed())
        self.assertEqual(_verdict(transition(machine, "either"), "a", HUMAN), Allowed())
        self.assertEqual(_verdict(transition(machine, "decide"), "a", HUMAN), Allowed())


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
        self.assertEqual([s.id for s in project(chain(*HAPPY))], ["P-1"])
        self.assertEqual(project([]), ())


def history(*steps: tuple[str, str, str, Status, dict[str, object]]) -> list[Record]:
    """A chain from (subject, command, to_state, status, fields) steps.

    A run that is not ok applied no transition, so its record names none: a
    record that did is not one any ledger can hold (see
    ``test_a_record_that_is_not_ok_and_names_a_transition_cannot_be_read``).
    """
    records: list[Record] = []
    for subject, command, to_state, status, fields in steps:
        ref = TransitionRef(subject, command, None, to_state, Fields.of(fields))
        records.append(
            make_record(records, call(invocation(command), status, ref if status is OK else None))
        )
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

    def test_a_record_that_is_not_ok_and_names_a_transition_cannot_be_read(self) -> None:
        (applied_one,) = history(("V-1", "propose", "proposed", OK, {"check": "c1"}))
        for status in (Status.REFUSED, Status.FAILED, Status.UNUSABLE):
            with self.subTest(status=status.value):
                line = {**applied_one.to_dict(), "status": status.value}
                with self.assertRaises(ValueError):
                    Record.from_dict(line)
                with self.assertRaises(ValueError):
                    call(invocation("revise"), status, applied_one.entry.effect.ref)  # type: ignore[union-attr]

    def test_a_call_without_a_transition_is_not_read(self) -> None:
        records = [make_record([], call(invocation("hello"), Status.OK))]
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

    def test_fold_agrees_with_project(self) -> None:
        records = history(
            ("V-2", "propose", "proposed", OK, {"title": "x"}),
            ("V-1", "propose", "proposed", OK, {}),
            ("V-2", "adopt", "active", OK, {}),
            ("V-1", "adopt", "active", Status.REFUSED, {}),
        )
        projected = project(records)
        for subject in projected:
            self.assertEqual(fold(records, subject.id), subject.state)
        self.assertIsNone(fold(records, "V-3"))
        self.assertEqual(project([]), ())

    def test_records_may_be_given_as_any_iterable(self) -> None:
        records = history(("V-1", "propose", "proposed", OK, {"title": "x"}))
        self.assertEqual(project(iter(records)), project(records))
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
            applied_ref = ref if status is OK else None  # a run that is not ok applied nothing
            records.append(make_record(records, call(invocation(ref.transition), status, applied_ref)))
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
    def test_r3_lists_transitions_out_of_state_with_verdicts(self) -> None:
        entries = {e.transition.name: e for e in allowed(PLAN, "proposed", AI)}
        self.assertEqual(set(entries), {"approve", "reject"})
        self.assertIsInstance(entries["approve"].verdict, NeedsHuman)

    def test_r3_human_is_allowed_the_same_steps(self) -> None:
        entries = allowed(PLAN, "proposed", HUMAN)
        self.assertTrue(all(e.verdict == Allowed() for e in entries))

    def test_r3_unreachable_transitions_carry_state_differs(self) -> None:
        entries = {
            e.transition.name: e
            for e in allowed(PLAN, "draft", AI, include_unreachable=True)
        }
        self.assertIsInstance(entries["done"].verdict, StateDiffers)
        self.assertEqual(entries["propose"].verdict, Allowed())

    def test_r3_no_state_offers_creating_transitions(self) -> None:
        names = [e.transition.name for e in allowed(PLAN, None, AI)]
        self.assertEqual(names, ["new"])


class NextStepsTest(unittest.TestCase):
    def test_r10_next_steps_come_from_state_via_allowed(self) -> None:
        steps = next_steps(PLAN, "proposed", AI, "P-1")
        by_name = {s.transition: s for s in steps}
        self.assertEqual(by_name["approve"].subject, "P-1")
        self.assertEqual(by_name["approve"].verdict, NeedsHuman("'approve' needs a human decision"))
        self.assertEqual(by_name["approve"].effect, "proposed -> approved")

    def test_r10_steps_that_create_a_subject_carry_none(self) -> None:
        (step,) = next_steps(PLAN, None, AI, None)
        self.assertEqual((step.transition, step.subject, step.verdict), ("new", None, Allowed()))

    def test_r1_an_ai_only_step_refused_to_a_human_does_not_say_it_needs_a_human(self) -> None:
        machine = Machine(("a", "b"), (
            Transition("make", (), "a", frozenset({ActorKind.AI})),
            Transition("check", ("a",), "b", frozenset({ActorKind.AI})),
        ))
        verdict = judge("a", transition(machine, "check"), HUMAN)
        self.assertIsInstance(verdict, NotForActor)
        self.assertEqual(verdict, NotForActor("'check' is for ai, not human"))
        (step,) = next_steps(machine, "a", HUMAN, "S-1")
        # The message reaches the step, so a reader of the step can say why.
        self.assertEqual(step.verdict, verdict)
        self.assertFalse(machine.transitions[1].human_only)
        self.assertTrue(transition(PLAN, "approve").human_only)

    def test_r10_allowed_step_is_allowed(self) -> None:
        steps = next_steps(PLAN, "approved", AI, "P-1")
        self.assertEqual([(s.transition, s.verdict) for s in steps], [("start", Allowed())])

    def test_r10_a_step_never_carries_state_differs(self) -> None:
        for state, subject in ((None, None), ("draft", "P-1"), ("proposed", "P-1")):
            for actor in (AI, HUMAN):
                for step in next_steps(PLAN, state, actor, subject):
                    self.assertIsInstance(step.verdict, (Allowed, NeedsHuman, NotForActor))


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
