import unittest

from agentapp.domain.machine import Step, Subject
from agentapp.domain.record import Fields
from agentapp.domain.subject_id import next_id, number_of


def subject(subject_id: str) -> Subject:
    return Subject(subject_id, "proposed", (Step("propose", None, "proposed", Fields()),))


def ids(*subject_ids: str) -> list[Subject]:
    return [subject(i) for i in subject_ids]


class NumberOfTest(unittest.TestCase):
    def test_the_number_of_an_id_of_the_prefix(self) -> None:
        self.assertEqual(number_of("V", "V-1"), 1)
        self.assertEqual(number_of("V", "V-120"), 120)
        self.assertEqual(number_of("PLAN", "PLAN-7"), 7)

    def test_an_id_of_another_shape_has_no_number(self) -> None:
        for other in ("V-01", "V-0", "V-1a", "V-", "V", "W-3", "V-1-2", "V--1", "V-1\n", " V-1", "V-٣"):
            self.assertIsNone(number_of("V", other), other)

    def test_the_prefix_is_not_a_pattern(self) -> None:
        self.assertIsNone(number_of("V.", "VX-1"))
        self.assertEqual(number_of("V.", "V.-1"), 1)


class NextIdTest(unittest.TestCase):
    def test_the_first_id_when_there_is_none(self) -> None:
        self.assertEqual(next_id([], "P"), "P-1")

    def test_one_past_the_highest(self) -> None:
        self.assertEqual(next_id(ids("P-1", "P-2"), "P"), "P-3")

    def test_a_gap_is_not_filled(self) -> None:
        self.assertEqual(next_id(ids("V-1", "V-3"), "V"), "V-4")

    def test_the_order_does_not_matter(self) -> None:
        self.assertEqual(next_id(ids("V-10", "V-2"), "V"), "V-11")

    def test_ids_of_another_shape_are_ignored(self) -> None:
        self.assertEqual(next_id(ids("V-01", "V-1a", "W-9", "V-2"), "V"), "V-3")
        self.assertEqual(next_id(ids("V-01", "V-1a", "W-9"), "V"), "V-1")

    def test_any_iterable_will_do(self) -> None:
        self.assertEqual(next_id(iter(ids("V-1")), "V"), "V-2")


if __name__ == "__main__":
    unittest.main()
