import unittest

from agentapp.management.base import BaseCommand, for_ai
from agentapp.management.registry import (
    BUILTIN_NAMES,
    CommandSpec,
    discover,
    find_commands,
    load_command_class,
    return_acceptable,
    return_problem,
    return_text,
    spec_from_class,
)
from tests.management.apps import HELLO, AppTestCase

BARE = (
    "from agentapp.management.base import BaseCommand\n"
    "class Command(BaseCommand):\n"
    "    def handle(self, *args, **options):\n"
    "        return 'x'\n"
)


class FindCommandsTest(AppTestCase):
    def test_modules_only_without_underscore_names_and_packages(self) -> None:
        self.add_command("beta", BARE)
        self.add_command("alpha", BARE)
        self.add_command("_private", BARE)
        (self.commands_dir / "pkg").mkdir()
        (self.commands_dir / "pkg" / "__init__.py").write_text("")
        (self.commands_dir / "notes.txt").write_text("x")
        self.assertEqual(find_commands(self.commands_dir), ["alpha", "beta"])

    def test_missing_directory_gives_nothing(self) -> None:
        self.assertEqual(find_commands(self.root / "nowhere"), [])

    def test_load_command_class_returns_the_class(self) -> None:
        self.add_command("hello", HELLO)
        command = load_command_class(self.package, "hello")
        self.assertTrue(issubclass(command, BaseCommand))
        self.assertEqual(command.help, "Say hello.")


class DiscoverTest(AppTestCase):
    def test_builtin_names_are_the_five(self) -> None:
        self.assertEqual(BUILTIN_NAMES, {"init", "status", "guide", "schema", "audit"})

    def test_builtin_name_clash_is_a_fatal_problem_not_a_crash(self) -> None:
        self.add_command("audit", BARE)
        self.add_command("hello", HELLO)
        found = discover(self.package, self.commands_dir)
        self.assertNotIn("audit", found.specs)
        self.assertIn("hello", found.specs)
        self.assertEqual([p.name for p in found.fatal], ["audit"])
        self.assertIn("rename", found.fatal[0].fix)

    def test_clashing_module_is_not_imported(self) -> None:
        self.add_command("init", "raise SystemExit('imported')\n")
        found = discover(self.package, self.commands_dir)
        self.assertEqual(len(found.fatal), 1)

    def test_framework_import_failure_points_to_our_base(self) -> None:
        self.add_command(
            "old",
            "from django.core.management.base import BaseCommand\n"
            "class Command(BaseCommand):\n    pass\n",
        )
        found = discover(self.package, self.commands_dir)
        self.assertEqual(found.specs, {})
        self.assertEqual(len(found.problems), 1)
        self.assertFalse(found.problems[0].fatal)
        self.assertIn("agentapp.management.base", found.problems[0].fix)

    def test_other_import_error_is_reported_with_its_text(self) -> None:
        self.add_command("broken", "raise ValueError('bad thing')\n")
        found = discover(self.package, self.commands_dir)
        self.assertIn("bad thing", found.problems[0].why)

    def test_module_without_a_command_class_is_a_problem(self) -> None:
        self.add_command("empty", "x = 1\n")
        found = discover(self.package, self.commands_dir)
        self.assertIn("Command", found.problems[0].why)

    def test_command_not_derived_from_base_is_a_problem(self) -> None:
        self.add_command("plain", "class Command:\n    pass\n")
        found = discover(self.package, self.commands_dir)
        self.assertIn("agentapp.management.base", found.problems[0].fix)

    def test_subject_must_name_an_argument(self) -> None:
        self.add_command(
            "go",
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='go', subject='missing')\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *a, **o):\n        return {}\n",
        )
        found = discover(self.package, self.commands_dir)
        self.assertIn("missing", found.problems[0].why)

    def test_no_commands_package_means_no_commands(self) -> None:
        found = discover(self.package, self.root / "nowhere")
        self.assertEqual((found.specs, found.problems), ({}, ()))


class SpecTest(unittest.TestCase):
    def test_spec_from_a_marked_class(self) -> None:
        @for_ai(transition="approve", subject="plan_id")
        class Command(BaseCommand):
            help = "Approve."

            def add_arguments(self, parser) -> None:
                parser.add_argument("plan_id", help="the plan")
                parser.add_argument("--reason", required=True)

            def handle(self, *args, **options):
                return {}

        spec = spec_from_class("approve", Command)
        self.assertEqual(
            (spec.name, spec.help, spec.marked, spec.transition, spec.subject_arg),
            ("approve", "Approve.", True, "approve", "plan_id"),
        )
        by_dest = {a.dest: a for a in spec.arguments}
        self.assertEqual(sorted(by_dest), ["plan_id", "reason"])
        self.assertEqual(by_dest["plan_id"].flags, ())
        self.assertTrue(by_dest["reason"].required)
        self.assertEqual(by_dest["reason"].flags, ("--reason",))

    def test_spec_from_an_unmarked_class(self) -> None:
        class Command(BaseCommand):
            def handle(self, *args, **options):
                return None

        spec = spec_from_class("x", Command)
        self.assertEqual((spec.marked, spec.transition, spec.subject_arg), (False, None, None))
        self.assertEqual(spec.arguments, ())


class ReturnValueTest(unittest.TestCase):
    """R11: a dict may be returned only by a marked command."""

    def spec(self, marked: bool) -> CommandSpec:
        return CommandSpec("c", "", (), marked, None, None)

    def test_str_and_none_are_always_acceptable(self) -> None:
        for marked in (False, True):
            for value in ("text", "", None):
                self.assertTrue(return_acceptable(self.spec(marked), value))

    def test_dict_only_when_marked(self) -> None:
        self.assertFalse(return_acceptable(self.spec(False), {"a": 1}))
        self.assertTrue(return_acceptable(self.spec(True), {"a": 1}))

    def test_unmarked_dict_problem_names_for_ai(self) -> None:
        why, fix = return_problem(self.spec(False), {"a": 1})
        self.assertIn("dict", why)
        self.assertIn("for_ai", fix)

    def test_other_types_are_never_acceptable(self) -> None:
        for marked in (False, True):
            self.assertFalse(return_acceptable(self.spec(marked), 5))
            self.assertFalse(return_acceptable(self.spec(marked), [1]))

    def test_text_is_a_true_string_only(self) -> None:
        self.assertEqual(return_text("hi"), "hi")
        for value in ("", None, 0, {}, {"a": 1}):
            self.assertEqual(return_text(value), "")


if __name__ == "__main__":
    unittest.main()
