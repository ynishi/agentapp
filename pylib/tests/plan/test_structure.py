"""The plan commands keep the fields ``machine.KEEPS`` pairs with their transition."""

import unittest
from pathlib import Path

import plan
from agentapp.management.base import Tied
from agentapp.management.registry import discover
from plan import machine


class CommandsKeepWhatKeepsPairsTest(unittest.TestCase):
    def test_each_tied_command_keeps_what_its_transition_keeps(self) -> None:
        found = discover("plan", Path(next(iter(plan.__path__))) / "management" / "commands")
        self.assertEqual(found.problems, ())
        tied = [s for s in found.specs.values() if isinstance(s.role, Tied)]
        self.assertGreaterEqual(len(tied), len(machine.MACHINE.transitions))
        for spec in tied:
            assert isinstance(spec.role, Tied)
            with self.subTest(spec.name):
                self.assertEqual(spec.role.keeps, machine.KEEPS.get(spec.role.transition, ()))


if __name__ == "__main__":
    unittest.main()
