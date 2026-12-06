"""V-5: a command written only in the documented form is found and loads unchanged."""

import ast
import unittest
from pathlib import Path

from agentapp.domain.machine import Machine
from agentapp.management.base import CommandError, Unmarked
from agentapp.management.registry import (
    discover,
    find_commands,
    load_command_class,
    return_text,
)
from tests.management.apps import HELLO, AppTestCase

PACKAGE = Path(__file__).resolve().parents[1] / "agentapp"


class DocumentedFormTest(AppTestCase):
    def test_hello_is_discovered_and_its_class_loads_unchanged(self) -> None:
        self.add_command("hello", HELLO)
        self.assertEqual(find_commands(self.commands_dir), ["hello"])
        found = discover(self.package, self.commands_dir, Machine((), ()))
        self.assertEqual(found.problems, ())
        spec = found.specs["hello"]
        self.assertEqual(spec.role, Unmarked())
        self.assertEqual(spec.help, "Say hello.")
        self.assertEqual(
            sorted(a.dest for a in spec.arguments), ["shout", "who"]
        )
        # The source on disk is the documented form, byte for byte.
        self.assertEqual((self.commands_dir / "hello.py").read_text(), HELLO)

    def test_hello_runs_through_parser_and_handle_with_output_captured(self) -> None:
        self.add_command("hello", HELLO)
        command = load_command_class(self.package, "hello")()
        parser = command.create_parser("manage", "hello")
        result = command.handle(**vars(parser.parse_args(["bob", "--shout"])))
        self.assertIsNone(result)
        self.assertEqual(command.stdout.getvalue(), "hello BOB\n")
        self.assertEqual(return_text(result), "")

    def test_command_error_from_handle_is_the_documented_exception(self) -> None:
        self.add_command(
            "fail",
            "from agentapp.management.base import BaseCommand, CommandError\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        raise CommandError('nope', returncode=4)\n",
        )
        command = load_command_class(self.package, "fail")()
        with self.assertRaises(CommandError) as ctx:
            command.handle()
        self.assertEqual((str(ctx.exception), ctx.exception.returncode), ("nope", 4))


class NoBorrowedNamesTest(unittest.TestCase):
    def test_no_identifier_in_the_package_contains_the_other_framework_name(self) -> None:
        offenders = []
        for path in sorted(PACKAGE.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                names = []
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.append(node.name)
                elif isinstance(node, ast.Name):
                    names.append(node.id)
                elif isinstance(node, ast.Attribute):
                    names.append(node.attr)
                elif isinstance(node, ast.alias):
                    names.append(node.name)
                elif isinstance(node, ast.ImportFrom):
                    names.append(node.module or "")
                offenders += [(path.name, n) for n in names if "django" in n.lower()]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
