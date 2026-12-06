"""The viewpoint commands read subjects, never the raw records; views.py stays pure.

The fields a transition keeps are declared once, on the transition in
``machine.MACHINE`` (``Transition.keeps``): discovery holds the commands to
them, and ``views`` reads exactly those.
"""

import ast
import unittest
from pathlib import Path

from agentapp.domain.machine import Step, Subject
from agentapp.domain.record import Fields
from agentapp.management.registry import TiedTo, TiedToMissing
from tests.domain.test_purity import imported_modules, is_forbidden
from tests.management.viewpoint_app import specs
from viewpoint import machine
from viewpoint.views import Unreadable, view_of

APP = Path(__file__).resolve().parents[2] / "viewpoint"
COMMANDS = APP / "management" / "commands"

# What each transition that keeps fields keeps, as the machine declares it.
KEEPS: dict[str, tuple[str, ...]] = {
    t.name: t.keeps for t in machine.MACHINE.transitions if t.keeps
}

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
        given = fields if name == transition else kept(KEEPS.get(name, ()))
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
        self.assertEqual(set(LEAD_IN), set(KEEPS))

    def test_a_step_with_exactly_the_kept_fields_reads(self) -> None:
        for transition, names in KEEPS.items():
            with self.subTest(transition):
                found = view_of(subject_through(transition, kept(names)))
                self.assertNotIsInstance(found, Unreadable, found)

    def test_a_step_without_any_one_kept_field_does_not_read(self) -> None:
        for transition, names in KEEPS.items():
            for left_out in names:
                with self.subTest(transition, left_out=left_out):
                    fields = kept(tuple(n for n in names if n != left_out))
                    found = view_of(subject_through(transition, fields))
                    self.assertIsInstance(found, Unreadable)


class CommandsDiscoverWithTheMachineTest(unittest.TestCase):
    def test_every_command_discovers_with_no_problem_against_the_machine(self) -> None:
        # ``specs()`` discovers the app's commands with ``machine.MACHINE`` and
        # fails on any problem, so a command that lacks a name its transition
        # keeps would stop here.
        roles = [s.role for s in specs().values()]
        self.assertEqual([r for r in roles if isinstance(r, TiedToMissing)], [])
        self.assertGreaterEqual(
            len([r for r in roles if isinstance(r, TiedTo)]), len(machine.MACHINE.transitions)
        )


if __name__ == "__main__":
    unittest.main()
