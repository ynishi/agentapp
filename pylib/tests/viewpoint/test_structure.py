"""The viewpoint commands read subjects, never the raw records; views.py stays pure.

The fields a transition keeps are paired once, in ``machine.KEEPS``: the
commands declare them from there, and ``views`` reads exactly those.
"""

import ast
import unittest
from pathlib import Path

from agentapp.domain.machine import Step, Subject
from agentapp.domain.record import Fields
from agentapp.management.base import Tied
from tests.domain.test_purity import imported_modules, is_forbidden
from tests.management.viewpoint_app import specs
from viewpoint import machine
from viewpoint.views import Unreadable, view_of

APP = Path(__file__).resolve().parents[2] / "viewpoint"
COMMANDS = APP / "management" / "commands"

# The transitions taken before each transition that keeps fields, so that the
# subject ends in a state a viewpoint can be read in.
LEAD_IN: dict[str, tuple[str, ...]] = {
    machine.PROPOSE: (),
    machine.REVISE: (machine.PROPOSE, machine.ADOPT),
}


def records_references(source: str) -> list[int]:
    """The lines that refer to an attribute named ``records`` (``self.ai.records``, say)."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Attribute) and node.attr == "records"
    ]


def kept(names: tuple[str, ...]) -> Fields:
    return Fields.of({name: f"value of {name}" for name in names})


def subject_through(transition: str, fields: Fields) -> Subject:
    """A subject taken through the lead-in of ``transition`` and then it, with ``fields``.

    Each lead-in step keeps everything its transition keeps.
    """
    steps: list[Step] = []
    state = None
    for name in (*LEAD_IN[transition], transition):
        found = machine.MACHINE.find(name)
        assert found is not None, name
        given = fields if name == transition else kept(machine.KEEPS.get(name, ()))
        steps.append(Step(name, state, found.to_state, given))
        state = found.to_state
    return Subject("V-1", steps[-1].to_state, tuple(steps))


class CommandsReadSubjectsTest(unittest.TestCase):
    def test_no_command_refers_to_records(self) -> None:
        files = sorted(COMMANDS.glob("*.py"))
        self.assertGreaterEqual(len(files), 10)
        for path in files:
            self.assertEqual(records_references(path.read_text()), [], path.name)

    def test_the_checker_catches_a_read_of_records(self) -> None:
        self.assertEqual(records_references("x = self.ai.records\n"), [1])
        self.assertEqual(records_references("x = self.ai.subjects\n"), [])


class ViewsArePureTest(unittest.TestCase):
    def test_views_import_only_the_domain(self) -> None:
        found = imported_modules((APP / "views.py").read_text())
        self.assertEqual({n for n in found if is_forbidden(n)}, set())
        self.assertEqual(
            {n for n in found if n.startswith("agentapp.") and not n.startswith("agentapp.domain")},
            set(),
        )


class ViewsReadWhatKeepsPairsTest(unittest.TestCase):
    def test_every_transition_that_keeps_fields_has_a_lead_in_here(self) -> None:
        self.assertEqual(set(LEAD_IN), set(machine.KEEPS))

    def test_a_step_with_exactly_the_kept_fields_reads(self) -> None:
        for transition, names in machine.KEEPS.items():
            with self.subTest(transition):
                found = view_of(subject_through(transition, kept(names)))
                self.assertNotIsInstance(found, Unreadable, found)

    def test_a_step_without_any_one_kept_field_does_not_read(self) -> None:
        for transition, names in machine.KEEPS.items():
            for left_out in names:
                with self.subTest(transition, left_out=left_out):
                    fields = kept(tuple(n for n in names if n != left_out))
                    found = view_of(subject_through(transition, fields))
                    self.assertIsInstance(found, Unreadable)


class CommandsKeepWhatKeepsPairsTest(unittest.TestCase):
    def test_each_tied_command_keeps_what_its_transition_keeps(self) -> None:
        tied = [s for s in specs().values() if isinstance(s.role, Tied)]
        self.assertGreaterEqual(len(tied), len(machine.MACHINE.transitions))
        for spec in tied:
            assert isinstance(spec.role, Tied)
            with self.subTest(spec.name):
                self.assertEqual(spec.role.keeps, machine.KEEPS.get(spec.role.transition, ()))


if __name__ == "__main__":
    unittest.main()
