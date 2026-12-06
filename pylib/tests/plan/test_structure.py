"""The plan commands discover against the plan machine, which names what each transition keeps."""

import unittest
from pathlib import Path

import plan
from agentapp.management.registry import TiedTo, TiedToMissing, discover
from plan import machine


class CommandsDiscoverWithTheMachineTest(unittest.TestCase):
    def test_every_command_discovers_with_no_problem_against_the_machine(self) -> None:
        found = discover(
            "plan", Path(next(iter(plan.__path__))) / "management" / "commands", machine.MACHINE
        )
        self.assertEqual(found.problems, ())
        roles = [s.role for s in found.specs.values()]
        self.assertEqual([r for r in roles if isinstance(r, TiedToMissing)], [])
        self.assertGreaterEqual(
            len([r for r in roles if isinstance(r, TiedTo)]), len(machine.MACHINE.transitions)
        )


if __name__ == "__main__":
    unittest.main()
