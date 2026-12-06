import unittest

from agentapp.domain.machine import Step, Subject
from agentapp.domain.record import Fields
from viewpoint.machine import MACHINE
from viewpoint.views import (
    Active,
    Proposed,
    Rejected,
    Retired,
    Revising,
    Unreadable,
    as_data,
    in_force,
    view_of,
    viewpoints,
)

PROPOSE = Step("propose", None, "proposed", Fields.of({"title": "Errors", "check": "old"}))
ADOPT = Step("adopt", "proposed", "active", Fields())
REVISE = Step("revise", "active", "revising", Fields.of({"check": "new"}))
ADOPT_REVISION = Step("adopt", "revising", "active", Fields())
DECLINE = Step("decline", "revising", "active", Fields())
RETIRE = Step("retire", "revising", "retired", Fields())
REJECT = Step("reject", "proposed", "rejected", Fields())


def subject(*steps: Step, id: str = "V-1") -> Subject:
    return Subject(id, steps[-1].to_state, steps)


class ViewOfTest(unittest.TestCase):
    def test_a_proposal_is_not_in_force(self) -> None:
        self.assertEqual(view_of(subject(PROPOSE)), Proposed("V-1", "Errors", proposed="old"))

    def test_adopted_it_is_active_with_the_check_it_was_proposed_with(self) -> None:
        self.assertEqual(view_of(subject(PROPOSE, ADOPT)), Active("V-1", "Errors", "old"))

    def test_revised_it_keeps_the_old_check_in_force_and_holds_the_new_one(self) -> None:
        self.assertEqual(
            view_of(subject(PROPOSE, ADOPT, REVISE)),
            Revising("V-1", "Errors", check="old", proposed="new"),
        )

    def test_a_revision_that_is_adopted_replaces_the_check(self) -> None:
        self.assertEqual(
            view_of(subject(PROPOSE, ADOPT, REVISE, ADOPT_REVISION)),
            Active("V-1", "Errors", "new"),
        )

    def test_a_revision_that_is_declined_leaves_the_previous_check(self) -> None:
        self.assertEqual(
            view_of(subject(PROPOSE, ADOPT, REVISE, DECLINE)), Active("V-1", "Errors", "old")
        )

    def test_a_declined_revision_does_not_come_back_with_the_next_adopt(self) -> None:
        again = Step("revise", "active", "revising", Fields.of({"check": "third"}))
        self.assertEqual(
            view_of(subject(PROPOSE, ADOPT, REVISE, DECLINE, again)),
            Revising("V-1", "Errors", check="old", proposed="third"),
        )

    def test_retired_while_revising_it_is_retired(self) -> None:
        self.assertEqual(view_of(subject(PROPOSE, ADOPT, REVISE, RETIRE)), Retired("V-1", "Errors"))

    def test_a_rejected_proposal_is_rejected(self) -> None:
        self.assertEqual(view_of(subject(PROPOSE, REJECT)), Rejected("V-1", "Errors"))

    def test_a_rejected_proposal_that_kept_only_its_title_is_still_rejected(self) -> None:
        title_only = Step("propose", None, "proposed", Fields.of({"title": "Errors"}))
        self.assertEqual(view_of(subject(title_only, REJECT)), Rejected("V-1", "Errors"))

    def test_a_ledger_where_revise_led_back_to_proposed_reads_the_same(self) -> None:
        old_revise = Step("revise", "active", "proposed", Fields.of({"check": "new"}))
        self.assertEqual(
            view_of(subject(PROPOSE, ADOPT, old_revise)), Proposed("V-1", "Errors", "new")
        )
        self.assertEqual(
            view_of(subject(PROPOSE, ADOPT, old_revise, ADOPT)), Active("V-1", "Errors", "new")
        )

    def test_a_step_that_kept_no_fields_is_a_ledger_from_before_fields(self) -> None:
        bare = Step("propose", None, "proposed", Fields())
        found = view_of(subject(bare, ADOPT))
        assert isinstance(found, Unreadable)
        self.assertEqual((found.id, found.state), ("V-1", "active"))
        self.assertIn("before transitions kept fields", found.why)
        self.assertIn("propose it again", found.fix)

    def test_an_old_fieldless_revise_followed_by_an_unknown_state_is_a_broken_ledger(self) -> None:
        bare_revise = Step("revise", "active", "revising", Fields())
        found = view_of(Subject("V-1", "bogus", (PROPOSE, ADOPT, bare_revise)))
        assert isinstance(found, Unreadable)
        self.assertIn("audit verify", found.fix)
        self.assertNotIn("propose it again", found.fix)

    def test_a_fieldless_revise_that_leaves_no_check_to_decide_on_is_from_before_fields(
        self,
    ) -> None:
        bare_revise = Step("revise", "active", "revising", Fields())
        found = view_of(subject(PROPOSE, ADOPT, bare_revise))
        assert isinstance(found, Unreadable)
        self.assertIn("propose it again", found.fix)

    def test_an_earlier_fieldless_step_does_not_blame_a_later_disagreement(self) -> None:
        bare_revise = Step("revise", "active", "revising", Fields())
        found = view_of(Subject("V-1", "revising", (PROPOSE, ADOPT, bare_revise, DECLINE)))
        assert isinstance(found, Unreadable)
        self.assertIn("audit verify", found.fix)

    def test_a_state_and_values_that_disagree_are_a_broken_ledger(self) -> None:
        for broken in (
            Subject("V-1", "active", (PROPOSE,)),  # active, but never adopted
            Subject("V-1", "revising", (PROPOSE, ADOPT)),  # revising, but nothing revised
            Subject("V-1", "proposed", (PROPOSE, ADOPT)),  # proposed, but nothing pending
            Subject("V-1", "bogus", (PROPOSE,)),  # a state this does not know
        ):
            found = view_of(broken)
            assert isinstance(found, Unreadable)
            self.assertEqual(found.state, broken.state)
            self.assertIn("audit verify", found.fix, broken.state)
            self.assertNotIn("propose it again", found.fix)

    def test_a_check_that_is_not_text_is_not_a_check(self) -> None:
        number = Step("propose", None, "proposed", Fields.of({"title": "T", "check": 3}))
        self.assertIsInstance(view_of(subject(number)), Unreadable)


class StateTest(unittest.TestCase):
    def test_each_variant_names_one_state_of_the_machine(self) -> None:
        found = [
            v.state
            for v in (
                Proposed("V-1", "t", "c"), Active("V-1", "t", "c"),
                Revising("V-1", "t", "c", "p"), Rejected("V-1", "t"), Retired("V-1", "t"),
            )
        ]
        self.assertEqual(found, list(MACHINE.states))

    def test_an_unreadable_one_names_the_state_it_is_recorded_in(self) -> None:
        self.assertEqual(Unreadable("V-1", "active", "w", "f").state, "active")

    def test_the_state_of_a_readable_variant_cannot_be_given(self) -> None:
        with self.assertRaises(TypeError):
            Rejected("V-1", "t", "active")  # type: ignore[call-arg]


class AsDataTest(unittest.TestCase):
    def test_a_variant_is_its_own_fields_and_its_state(self) -> None:
        self.assertEqual(
            as_data(Revising("V-1", "t", "c", "p")),
            {"id": "V-1", "title": "t", "check": "c", "proposed": "p", "state": "revising"},
        )
        self.assertEqual(
            as_data(Rejected("V-1", "t")), {"id": "V-1", "title": "t", "state": "rejected"}
        )

    def test_the_state_comes_last_as_show_prints_it(self) -> None:
        self.assertEqual(
            list(as_data(Revising("V-1", "t", "c", "p"))),
            ["id", "title", "check", "proposed", "state"],
        )


class ViewpointsTest(unittest.TestCase):
    def test_each_subject_in_order(self) -> None:
        found = viewpoints([subject(PROPOSE, ADOPT, id="V-2"), subject(PROPOSE, id="V-1")])
        self.assertEqual(
            found, (Active("V-2", "Errors", "old"), Proposed("V-1", "Errors", "old"))
        )

    def test_one_unreadable_subject_is_a_value_next_to_the_readable_ones(self) -> None:
        found = viewpoints([subject(PROPOSE), Subject("V-2", "active", (PROPOSE,))])
        self.assertEqual(found[0], Proposed("V-1", "Errors", "old"))
        self.assertIsInstance(found[1], Unreadable)
        self.assertEqual(found[1].id, "V-2")


class InForceTest(unittest.TestCase):
    def test_active_and_revising_are_in_force_and_nothing_else(self) -> None:
        everything = (
            Proposed("V-1", "t", "c"), Active("V-2", "t", "c"), Revising("V-3", "t", "c", "p"),
            Rejected("V-4", "t"), Retired("V-5", "t"), Unreadable("V-6", "active", "w", "f"),
        )
        self.assertEqual([v.id for v in in_force(everything)], ["V-2", "V-3"])

    def test_a_viewpoint_being_revised_is_in_force_with_its_old_check(self) -> None:
        (found,) = in_force([view_of(subject(PROPOSE, ADOPT, REVISE))])
        self.assertEqual(found.check, "old")


if __name__ == "__main__":
    unittest.main()
