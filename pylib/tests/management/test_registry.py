import ast
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import GivenIds, Machine, Numbered, Transition
from agentapp.management.base import (
    BaseCommand,
    Marked,
    NoSubjectArg,
    Reads,
    SubjectArg,
    Unmarked,
    for_ai,
)
from agentapp.management.registry import (
    BUILTIN_DIR,
    BUILTIN_NAMES,
    CommandProblem,
    CommandSpec,
    CreatesBy,
    FromArgument,
    FromArgumentOrMachine,
    FromMachine,
    MovesBy,
    Role,
    TiedTo,
    TiedToMissing,
    commands_for,
    discover,
    find_commands,
    load_command_class,
    return_acceptable,
    return_problem,
    return_text,
    spec_from_class,
    subject_dest,
)
from tests.management.apps import HELLO, AppTestCase

BARE = (
    "from agentapp.management.base import BaseCommand\n"
    "class Command(BaseCommand):\n"
    "    def handle(self, *args, **options):\n"
    "        return 'x'\n"
)

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
# A machine whose one transition keeps nothing, and one with no transitions at all.
GO_MACHINE = Machine(("a",), (Transition("go", ("a",), "a", BOTH),))
EMPTY_MACHINE = Machine((), ())


def keeping_machine(keeps: tuple[str, ...], name: str = "go") -> Machine:
    """A machine with the one transition ``name``, which keeps ``keeps``."""
    return Machine(("a",), (Transition(name, ("a",), "a", BOTH, keeps=keeps),))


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
    def test_builtin_names_are_the_files_of_the_commands_directory(self) -> None:
        self.assertEqual(BUILTIN_NAMES, frozenset(find_commands(BUILTIN_DIR)))
        self.assertEqual(
            BUILTIN_NAMES,
            frozenset(p.stem for p in BUILTIN_DIR.glob("*.py") if not p.name.startswith("_")),
        )

    def test_the_six_commands_the_decision_promises_are_built_in(self) -> None:
        self.assertLessEqual({"init", "status", "guide", "emit", "schema", "audit"}, BUILTIN_NAMES)

    def test_every_module_of_the_builtin_directory_is_a_command(self) -> None:
        # A helper module without an underscore would become a built-in name and
        # crash --help, schema and the run itself, so each must define a Command.
        from agentapp.management.commands import builtin_class

        for name in BUILTIN_NAMES:
            with self.subTest(name=name):
                command = builtin_class(name)
                self.assertTrue(issubclass(command, BaseCommand))
                self.assertTrue(callable(getattr(command, "plan", None)))

    def test_builtin_name_clash_is_a_fatal_problem_not_a_crash(self) -> None:
        self.add_command("audit", BARE)
        self.add_command("hello", HELLO)
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertNotIn("audit", found.specs)
        self.assertIn("hello", found.specs)
        self.assertEqual([p.name for p in found.fatal], ["audit"])
        self.assertIn("rename", found.fatal[0].fix)

    def test_clashing_module_is_not_imported(self) -> None:
        self.add_command("init", "raise SystemExit('imported')\n")
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertEqual(len(found.fatal), 1)

    def test_framework_import_failure_points_to_our_base(self) -> None:
        self.add_command(
            "old",
            "from django.core.management.base import BaseCommand\n"
            "class Command(BaseCommand):\n    pass\n",
        )
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertEqual(found.specs, {})
        self.assertEqual(len(found.problems), 1)
        self.assertFalse(found.problems[0].fatal)
        self.assertIn("agentapp.management.base", found.problems[0].fix)

    def test_other_import_error_is_reported_with_its_text(self) -> None:
        self.add_command("broken", "raise ValueError('bad thing')\n")
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertIn("bad thing", found.problems[0].why)

    def test_module_without_a_command_class_is_a_problem(self) -> None:
        self.add_command("empty", "x = 1\n")
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertIn("Command", found.problems[0].why)

    def test_command_not_derived_from_base_is_a_problem(self) -> None:
        self.add_command("plain", "class Command:\n    pass\n")
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertIn("agentapp.management.base", found.problems[0].fix)

    def test_subject_must_name_an_argument(self) -> None:
        self.add_command(
            "go",
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='go', subject='missing')\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *a, **o):\n        return {}\n",
        )
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertIn("missing", found.problems[0].why)

    def test_subject_must_take_a_value(self) -> None:
        self.add_command(
            "go",
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='go', subject='force')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('--force', action='store_true')\n"
            "    def handle(self, *a, **o):\n        return {}\n",
        )
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertEqual(found.specs, {})
        self.assertIn("takes no value", found.problems[0].what)

    def test_subject_must_take_one_value_not_a_list(self) -> None:
        for name, argument in (
            ("many", "parser.add_argument('sid', nargs='+')"),
            ("one_list", "parser.add_argument('sid', nargs=1)"),
            ("appended", "parser.add_argument('--sid', action='append')"),
        ):
            with self.subTest(name):
                self.add_command(
                    name,
                    "from agentapp.management.base import BaseCommand, for_ai\n"
                    "@for_ai(transition='go', subject='sid')\n"
                    "class Command(BaseCommand):\n"
                    "    def add_arguments(self, parser):\n"
                    f"        {argument}\n"
                    "    def handle(self, *a, **o):\n        return {}\n",
                )
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertEqual(found.specs, {})
        self.assertEqual(len(found.problems), 3)
        for problem in found.problems:
            self.assertIn("takes a list", problem.what)

    def test_an_optional_value_is_one_value_not_a_list(self) -> None:
        self.add_command(
            "maybe",
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='go', subject='sid')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('sid', nargs='?')\n"
            "    def handle(self, *a, **o):\n        return {}\n",
        )
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertEqual((list(found.specs), found.problems), (["maybe"], ()))

    def test_no_commands_package_means_no_commands(self) -> None:
        found = discover(self.package, self.root / "nowhere", EMPTY_MACHINE)
        self.assertEqual((found.specs, found.problems), ({}, ()))

    def tied(self, name: str, arguments: str, transition: str = "go") -> None:
        """A command tied to ``transition`` with the subject ``sid`` and the given arguments."""
        self.add_command(
            name,
            "from agentapp.management.base import BaseCommand, for_ai\n"
            f"@for_ai(transition={transition!r}, subject='sid')\n"
            "class Command(BaseCommand):\n"
            "    def add_arguments(self, parser):\n"
            "        parser.add_argument('sid')\n"
            f"        {arguments}\n"
            "    def handle(self, *a, **o):\n        return {}\n",
        )

    def test_keeps_may_name_required_arguments_and_positionals_that_take_a_value(self) -> None:
        machine = keeping_machine(("title", "check"))
        self.tied(
            "go",
            "parser.add_argument('title')\n        parser.add_argument('--check', required=True)",
        )
        found = discover(self.package, self.commands_dir, machine)
        self.assertEqual(found.problems, ())
        self.assertEqual(
            found.specs["go"].role, TiedTo(machine.transitions[0], MovesBy(SubjectArg("sid")))
        )

    def test_keeps_must_name_an_argument_the_command_has(self) -> None:
        self.tied("go", "pass")
        found = discover(self.package, self.commands_dir, keeping_machine(("nothing",)))
        self.assertEqual(found.specs, {})
        self.assertIn("nothing", found.problems[0].why)

    def test_keeps_must_not_name_the_subject(self) -> None:
        self.tied("go", "pass")
        found = discover(self.package, self.commands_dir, keeping_machine(("sid",)))
        self.assertEqual(found.specs, {})
        self.assertIn("subject", found.problems[0].why)

    def test_keeps_must_not_name_an_argument_that_is_not_required(self) -> None:
        self.tied("go", "parser.add_argument('--note')")
        found = discover(self.package, self.commands_dir, keeping_machine(("note",)))
        self.assertEqual(found.specs, {})
        self.assertIn("not required", found.problems[0].why)

    def test_keeps_must_not_name_an_optional_positional(self) -> None:
        self.tied("go", "parser.add_argument('note', nargs='?')")
        found = discover(self.package, self.commands_dir, keeping_machine(("note",)))
        self.assertEqual(found.specs, {})
        self.assertIn("not required", found.problems[0].why)

    def test_keeps_must_not_name_a_flag_that_takes_no_value(self) -> None:
        self.tied("go", "parser.add_argument('--loud', action='store_true')")
        found = discover(self.package, self.commands_dir, keeping_machine(("loud",)))
        self.assertEqual(found.specs, {})
        self.assertIn("no value", found.problems[0].why)

    def test_only_a_command_lacking_an_argument_its_transition_keeps_is_refused(self) -> None:
        self.tied("alpha", "parser.add_argument('--title', required=True)")
        self.tied("beta", "pass")
        self.tied("gamma", "parser.add_argument('--title', required=True)")
        self.tied("other", "pass", transition="elsewhere")
        found = discover(self.package, self.commands_dir, keeping_machine(("title",)))
        self.assertEqual(sorted(found.specs), ["alpha", "gamma", "other"])
        (problem,) = found.problems
        self.assertEqual(problem.name, "beta")
        self.assertFalse(problem.fatal)
        self.assertIn("title", problem.why)

    def test_a_command_tied_to_a_transition_the_machine_lacks_is_a_spec_not_a_problem(self) -> None:
        self.tied("lost", "pass", transition="ghost")
        found = discover(self.package, self.commands_dir, keeping_machine(("title",)))
        self.assertEqual(found.problems, ())
        self.assertEqual(found.specs["lost"].role, TiedToMissing("ghost", SubjectArg("sid")))
        self.assertEqual(found.specs["lost"].transition, "ghost")

    def test_a_command_that_says_it_reads_is_a_command_of_the_app_after_discovery(self) -> None:
        self.add_command(
            "peek",
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(reads=True)\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        return {'a': 1}\n",
        )
        found = discover(self.package, self.commands_dir, GO_MACHINE)
        self.assertEqual(found.problems, ())
        self.assertEqual(found.specs["peek"].role, Reads())


class BuiltinNamesFromZipTest(unittest.TestCase):
    def test_builtin_names_are_found_when_the_package_is_imported_from_a_zip(self) -> None:
        """Zip up the agentapp package (its .py files only), import the registry from
        that zip alone in a fresh interpreter, and check it still lists every built-in
        command: the modules of ``management/commands/`` with no leading underscore."""
        package_dir = Path(__file__).resolve().parents[2] / "agentapp"
        expected = sorted(
            p.stem for p in (package_dir / "management" / "commands").glob("*.py")
            if not p.name.startswith("_")
        )
        code = (
            "import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import agentapp.management.registry as registry\n"
            "assert registry.__file__.startswith(sys.argv[1]), registry.__file__\n"
            "print(sorted(registry.BUILTIN_NAMES))\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "agentapp.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                for path in sorted(package_dir.rglob("*.py")):
                    zf.write(path, path.relative_to(package_dir.parent).as_posix())
            result = subprocess.run(
                [sys.executable, "-I", "-c", code, str(archive)],
                capture_output=True, text=True, check=False, timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ast.literal_eval(result.stdout.strip()), expected)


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

        machine = Machine(("a", "b"), (Transition("approve", ("a",), "b", BOTH),))
        spec = spec_from_class("approve", Command, machine)
        self.assertEqual(
            (spec.name, spec.help, spec.role, spec.transition),
            (
                "approve", "Approve.",
                TiedTo(machine.transitions[0], MovesBy(SubjectArg("plan_id"))), "approve",
            ),
        )
        self.assertEqual(subject_dest(spec), "plan_id")
        by_dest = {a.dest: a for a in spec.arguments}
        self.assertEqual(sorted(by_dest), ["plan_id", "reason"])
        self.assertEqual(by_dest["plan_id"].flags, ())
        self.assertTrue(by_dest["reason"].required)
        self.assertEqual(by_dest["reason"].flags, ("--reason",))

    def test_spec_reads_whether_an_argument_takes_a_value_and_which_values_it_accepts(self) -> None:
        class Command(BaseCommand):
            def add_arguments(self, parser) -> None:
                parser.add_argument("kind", choices=["a", "b"])
                parser.add_argument("--mode", choices=["fast", "slow"])
                parser.add_argument("--loud", action="store_true")
                parser.add_argument("--count", type=int, default=1)

            def handle(self, *args, **options):
                return None

        by_dest = {a.dest: a for a in spec_from_class("x", Command, EMPTY_MACHINE).arguments}
        self.assertEqual((by_dest["kind"].takes_value, by_dest["kind"].choices), (True, ("a", "b")))
        self.assertEqual((by_dest["mode"].takes_value, by_dest["mode"].choices), (True, ("fast", "slow")))
        self.assertEqual((by_dest["loud"].takes_value, by_dest["loud"].choices), (False, None))
        self.assertEqual((by_dest["count"].takes_value, by_dest["count"].choices), (True, None))

    def test_spec_from_an_unmarked_class(self) -> None:
        class Command(BaseCommand):
            def handle(self, *args, **options):
                return None

        spec = spec_from_class("x", Command, EMPTY_MACHINE)
        self.assertEqual((spec.role, spec.transition, subject_dest(spec)), (Unmarked(), None, None))
        self.assertEqual(spec.arguments, ())

    def test_spec_from_a_class_marked_without_a_transition(self) -> None:
        @for_ai
        class Command(BaseCommand):
            pass

        spec = spec_from_class("x", Command, EMPTY_MACHINE)
        self.assertEqual((spec.role, spec.transition, subject_dest(spec)), (Marked(), None, None))

    def test_spec_from_a_class_that_says_it_reads_has_the_reads_role_and_no_transition(self) -> None:
        @for_ai(reads=True)
        class Command(BaseCommand):
            def add_arguments(self, parser) -> None:
                parser.add_argument("--limit")

        spec = spec_from_class("x", Command, GO_MACHINE)
        self.assertEqual((spec.role, spec.transition, subject_dest(spec)), (Reads(), None, None))
        self.assertEqual([a.dest for a in spec.arguments], ["limit"])

    def test_spec_carries_the_transition_of_the_machine_it_is_tied_to(self) -> None:
        @for_ai(transition="propose")
        class Command(BaseCommand):
            def add_arguments(self, parser) -> None:
                parser.add_argument("title")

        machine = keeping_machine(("title",), "propose")
        spec = spec_from_class("propose", Command, machine)
        self.assertEqual(spec.role, TiedTo(machine.transitions[0], MovesBy(NoSubjectArg())))
        self.assertEqual(spec.role.transition.keeps, ("title",))  # type: ignore[union-attr]
        self.assertIsNone(subject_dest(spec))

    def test_spec_tied_to_a_transition_the_machine_lacks_keeps_the_name_and_the_subject(self) -> None:
        @for_ai(transition="ghost", subject="sid")
        class Command(BaseCommand):
            def add_arguments(self, parser) -> None:
                parser.add_argument("sid")

        spec = spec_from_class("ghost", Command, EMPTY_MACHINE)
        self.assertEqual(spec.role, TiedToMissing("ghost", SubjectArg("sid")))
        self.assertEqual((spec.transition, subject_dest(spec)), ("ghost", "sid"))


@for_ai(transition="new", subject="sid")
class _CreateWithId(BaseCommand):
    def add_arguments(self, parser) -> None:
        parser.add_argument("sid")


@for_ai(transition="new")
class _CreateWithoutId(BaseCommand):
    pass


class CreationTest(AppTestCase):
    """Where a creating command's new id comes from is decided once, at discovery.

    It follows from whether the command has an argument for the id and from the
    machine's ``ids``, and from nothing a call gives.
    """

    NEW = Transition("new", (), "a", BOTH)

    def machine(self, ids: Numbered | GivenIds) -> Machine:
        return Machine(("a",), (self.NEW,), ids=ids)

    def test_a_creating_command_gets_its_id_from_the_argument_the_machine_or_both(self) -> None:
        for command, ids, new_id in (
            (_CreateWithId, GivenIds(), FromArgument("sid")),
            (_CreateWithId, Numbered("P"), FromArgumentOrMachine("sid", Numbered("P"))),
            (_CreateWithoutId, Numbered("P"), FromMachine(Numbered("P"))),
        ):
            with self.subTest(command=command.__name__, ids=ids):
                spec = spec_from_class("new", command, self.machine(ids))
                self.assertEqual(spec.role, TiedTo(self.NEW, CreatesBy(new_id)))  # type: ignore[union-attr]

    def test_the_subject_argument_is_the_one_that_gives_the_id_when_there_is_one(self) -> None:
        for command, ids, dest in (
            (_CreateWithId, GivenIds(), "sid"),
            (_CreateWithId, Numbered("P"), "sid"),
            (_CreateWithoutId, Numbered("P"), None),
        ):
            with self.subTest(command=command.__name__, ids=ids):
                spec = spec_from_class("new", command, self.machine(ids))
                self.assertEqual(subject_dest(spec), dest)  # type: ignore[arg-type]

    def test_a_creating_command_with_no_id_argument_in_a_machine_that_gives_no_ids_is_a_problem(
        self,
    ) -> None:
        problem = spec_from_class("new", _CreateWithoutId, self.machine(GivenIds()))
        self.assertEqual(
            problem,
            CommandProblem(
                "new",
                "command 'new' creates a subject but nothing gives its id",
                "the machine gives new subjects no ids (GivenIds), and the command takes no id argument",
                "declare ids=Numbered(<prefix>) on the app's Machine, or give the command an "
                "argument for the id and name it in for_ai(subject=...)",
            ),
        )

    def test_discovery_leaves_that_command_out_of_the_specs_and_reports_it(self) -> None:
        self.add_command(
            "new",
            "from agentapp.management.base import BaseCommand, for_ai\n"
            "@for_ai(transition='new')\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *a, **o):\n        return {}\n",
        )
        self.add_command("hello", HELLO)
        found = discover(self.package, self.commands_dir, self.machine(GivenIds()))
        self.assertEqual(list(found.specs), ["hello"])
        (problem,) = found.problems
        self.assertEqual((problem.name, problem.fatal), ("new", False))
        self.assertIn("nothing gives its id", problem.what)
        # With ids declared, the same command is a command.
        found = discover(self.package, self.commands_dir, self.machine(Numbered("P")))
        self.assertEqual((sorted(found.specs), found.problems), (["hello", "new"], ()))

    def test_a_command_that_moves_a_subject_needs_no_ids_from_the_machine(self) -> None:
        @for_ai(transition="go")
        class Command(BaseCommand):
            pass

        spec = spec_from_class("go", Command, GO_MACHINE)
        self.assertEqual(spec.role, TiedTo(GO_MACHINE.transitions[0], MovesBy(NoSubjectArg())))  # type: ignore[union-attr]


class CommandsForTest(unittest.TestCase):
    def spec(self, name: str, transition: str | None) -> CommandSpec:
        role: Role = (
            Marked() if transition is None
            else TiedTo(Transition(transition, ("a",), "a", BOTH), MovesBy(NoSubjectArg()))
        )
        return CommandSpec(name, "", (), role)

    def test_the_commands_of_a_transition_in_the_order_of_their_names(self) -> None:
        specs = {s.name: s for s in (
            self.spec("zeta", "go"), self.spec("alpha", "go"), self.spec("mid", "stop"),
            self.spec("plain", None),
        )}
        self.assertEqual([s.name for s in commands_for("go", specs)], ["alpha", "zeta"])
        self.assertEqual([s.name for s in commands_for("stop", specs)], ["mid"])

    def test_a_transition_no_command_takes_has_none(self) -> None:
        self.assertEqual(commands_for("go", {"a": self.spec("a", "stop")}), ())
        self.assertEqual(commands_for("go", {}), ())


class ReturnValueTest(unittest.TestCase):
    """R11: a dict may be returned only by a marked command (``Marked``, ``TiedTo`` or ``TiedToMissing``)."""

    TIED = TiedTo(Transition("t", ("a",), "a", BOTH), MovesBy(SubjectArg("s")))
    ROLES = (Unmarked(), Marked(), Reads(), TIED, TiedToMissing("t", SubjectArg("s")))

    def spec(self, role: Role) -> CommandSpec:
        return CommandSpec("c", "", (), role)

    def test_str_and_none_are_always_acceptable(self) -> None:
        for role in self.ROLES:
            for value in ("text", "", None):
                self.assertTrue(return_acceptable(self.spec(role), value))

    def test_dict_only_when_marked(self) -> None:
        self.assertFalse(return_acceptable(self.spec(Unmarked()), {"a": 1}))
        self.assertTrue(return_acceptable(self.spec(Marked()), {"a": 1}))
        self.assertTrue(return_acceptable(self.spec(Reads()), {"a": 1}))
        self.assertTrue(return_acceptable(self.spec(self.TIED), {"a": 1}))
        self.assertTrue(
            return_acceptable(self.spec(TiedToMissing("t", SubjectArg("s"))), {"a": 1})
        )

    def test_unmarked_dict_problem_names_for_ai(self) -> None:
        why, fix = return_problem(self.spec(Unmarked()), {"a": 1})
        self.assertIn("dict", why)
        self.assertIn("for_ai", fix)

    def test_other_types_are_never_acceptable(self) -> None:
        for role in self.ROLES:
            self.assertFalse(return_acceptable(self.spec(role), 5))
            self.assertFalse(return_acceptable(self.spec(role), [1]))

    def test_text_is_a_true_string_only(self) -> None:
        self.assertEqual(return_text("hi"), "hi")
        for value in ("", None, 0, {}, {"a": 1}):
            self.assertEqual(return_text(value), "")


if __name__ == "__main__":
    unittest.main()
