"""The viewpoint commands read subjects, never the raw records; views.py stays pure."""

import ast
import unittest
from pathlib import Path

from tests.domain.test_purity import imported_modules, is_forbidden

APP = Path(__file__).resolve().parents[2] / "viewpoint"
COMMANDS = APP / "management" / "commands"


def records_references(source: str) -> list[int]:
    """The lines that refer to an attribute named ``records`` (``self.ai.records``, say)."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Attribute) and node.attr == "records"
    ]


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


if __name__ == "__main__":
    unittest.main()
