import argparse
import contextlib
import io
import unittest

from agentapp.domain.actor import DEFAULT_ACTOR
from agentapp.domain.machine import AtSubject, NoSubject
from agentapp.domain.outcome import Status
from agentapp.domain.record import Fields, TransitionRef, make_record
from agentapp.management.base import (
    UNSUPPORTED_FLAGS,
    UNSUPPORTED_OPTIONS,
    AiContext,
    BaseCommand,
    CommandError,
    CommandParser,
    Marked,
    NoSubjectArg,
    OutputWrapper,
    Reads,
    Refused,
    SubjectArg,
    Tied,
    Unmarked,
    for_ai,
    marker_of,
    parse_call_arguments,
    refuse_unsupported_flags,
    unsupported_error,
    unsupported_flag,
)
from tests.domain.samples import call, invocation


class Greeter(BaseCommand):
    help = "Greets."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("name")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--reason", required=True)

    def handle(self, *args, **options):
        return options


class DjangoFormTest(unittest.TestCase):
    """The rows of the correspondence table that carry no marker."""

    def test_only_handle_is_required(self) -> None:
        class Bare(BaseCommand):
            pass

        with self.assertRaises(NotImplementedError):
            Bare().handle()

        class Minimal(BaseCommand):
            def handle(self, *args, **options):
                return "x"

        self.assertEqual(Minimal().handle(), "x")

    def test_help_is_the_parser_description(self) -> None:
        parser = Greeter().create_parser("manage", "greet")
        self.assertEqual(parser.description, "Greets.")
        self.assertEqual(parser.prog, "manage greet")

    def test_parser_is_an_argparse_subclass_and_add_arguments_is_used(self) -> None:
        parser = Greeter().create_parser("manage", "greet")
        self.assertIsInstance(parser, argparse.ArgumentParser)
        self.assertIsInstance(parser, CommandParser)
        ns = parser.parse_args(["bob", "--reason", "r"])
        self.assertEqual((ns.name, ns.reason, ns.dry_run), ("bob", "r", False))

    def test_handle_receives_options(self) -> None:
        options = vars(Greeter().create_parser("m", "g").parse_args(["a", "--reason", "r"]))
        self.assertEqual(Greeter().handle(**options)["name"], "a")

    def test_default_options_are_accepted(self) -> None:
        parser = Greeter().create_parser("m", "g")
        ns = parser.parse_args(["a", "--reason", "r", "-v", "2", "--traceback", "--no-color"])
        self.assertEqual(ns.verbosity, 2)
        self.assertTrue(ns.traceback)
        self.assertTrue(ns.no_color)

    def test_version_option_prints_and_exits(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            Greeter().create_parser("m", "g").parse_args(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertTrue(out.getvalue().strip())

    def test_options_the_framework_lacks_are_not_defined_but_nameable(self) -> None:
        parser = Greeter().create_parser("m", "g")
        known = {a.dest for a in parser._actions}
        for dest in UNSUPPORTED_OPTIONS:
            self.assertNotIn(dest, known)

    def test_the_unsupported_flags_come_from_the_options(self) -> None:
        self.assertEqual(unsupported_flag("skip_checks"), "--skip-checks")
        self.assertEqual(unsupported_flag("settings"), "--settings")
        self.assertEqual(
            UNSUPPORTED_FLAGS, frozenset(unsupported_flag(d) for d in UNSUPPORTED_OPTIONS)
        )
        self.assertEqual(len(UNSUPPORTED_FLAGS), len(UNSUPPORTED_OPTIONS))

    def test_one_function_words_the_unsupported_error(self) -> None:
        error = unsupported_error("--settings")
        self.assertIsInstance(error, CommandError)
        self.assertEqual(str(error), "Error: --settings is not supported by this framework")
        self.assertEqual(
            str(unsupported_error("settings")), "Error: settings is not supported by this framework"
        )

    def test_one_function_scans_tokens_for_an_unsupported_flag(self) -> None:
        with self.assertRaises(CommandError) as raised:
            refuse_unsupported_flags(["P-1", "--skip-checks=1"])
        self.assertEqual(str(raised.exception), str(unsupported_error("--skip-checks")))
        refuse_unsupported_flags(["settings", "--", "--settings"])  # positional, not refused

    def test_stdout_write_adds_a_newline_unless_present_or_ending_empty(self) -> None:
        out = OutputWrapper()
        out.write("a")
        out.write("b\n")
        out.write("c", ending="")
        out.write()
        self.assertEqual(out.getvalue(), "a\nb\nc\n")

    def test_stdout_write_passes_on_to_a_target_and_applies_style(self) -> None:
        target = io.StringIO()
        out = OutputWrapper(target)
        out.write("x", style_func=str.upper)
        self.assertEqual(target.getvalue(), "X\n")
        self.assertEqual(out.getvalue(), "X\n")

    def test_command_has_stdout_and_stderr_wrappers(self) -> None:
        command = Greeter()
        self.assertIsInstance(command.stdout, OutputWrapper)
        command.stderr.write("oops")
        self.assertEqual(command.stderr.getvalue(), "oops\n")


class ErrorsTest(unittest.TestCase):
    def test_command_error_message_and_returncode(self) -> None:
        err = CommandError("boom")
        self.assertEqual(str(err), "boom")
        self.assertEqual(err.returncode, 1)
        self.assertEqual(CommandError("x", returncode=3).returncode, 3)

    def test_refused_is_a_command_error(self) -> None:
        self.assertTrue(issubclass(Refused, CommandError))
        self.assertEqual(Refused("no").returncode, 1)

    def test_argument_error_from_code_is_a_command_error(self) -> None:
        parser = Greeter().create_parser("m", "g")
        with self.assertRaises(CommandError) as ctx:
            parser.parse_args(["--reason", "r"])
        self.assertTrue(str(ctx.exception).startswith("Error: "))
        self.assertIn("name", str(ctx.exception))

    def test_argument_error_from_command_line_exits_2(self) -> None:
        parser = Greeter().create_parser("m", "g", called_from_command_line=True)
        self.assertTrue(parser.called_from_command_line)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            parser.parse_args(["--reason", "r"])
        self.assertEqual(ctx.exception.code, 2)

    def test_missing_args_message(self) -> None:
        parser = CommandParser(missing_args_message="give me something")
        with self.assertRaises(CommandError) as ctx:
            parser.parse_args([])
        self.assertEqual(str(ctx.exception), "Error: give me something")


class CallOptionsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = Greeter().create_parser("m", "g")

    def test_required_option_by_keyword_passes_through_the_parser(self) -> None:
        got = parse_call_arguments(self.parser, ["bob"], {"reason": "why"})
        self.assertEqual((got["name"], got["reason"], got["dry_run"]), ("bob", "why", False))

    def test_required_option_missing_is_a_command_error(self) -> None:
        with self.assertRaises(CommandError) as ctx:
            parse_call_arguments(self.parser, ["bob"], {})
        self.assertTrue(str(ctx.exception).startswith("Error: "))

    def test_dest_and_dashed_names_are_both_accepted(self) -> None:
        for key in ("dry_run",):
            got = parse_call_arguments(self.parser, ["a"], {"reason": "r", key: True})
            self.assertTrue(got["dry_run"])

    def test_unknown_name_is_a_type_error(self) -> None:
        with self.assertRaises(TypeError) as ctx:
            parse_call_arguments(self.parser, ["a"], {"reason": "r", "nope": 1})
        self.assertIn("nope", str(ctx.exception))

    def test_an_option_of_a_required_exclusive_group_given_by_keyword_satisfies_it(self) -> None:
        class Either(BaseCommand):
            def add_arguments(self, parser: CommandParser) -> None:
                group = parser.add_mutually_exclusive_group(required=True)
                group.add_argument("--by-id", type=int)
                group.add_argument("--all", action="store_true")

            def handle(self, *args, **options):
                return None

        parser = Either().create_parser("m", "either")
        self.assertEqual(parse_call_arguments(parser, [], {"by_id": 3})["by_id"], 3)
        self.assertTrue(parse_call_arguments(parser, [], {"all": True})["all"])
        with self.assertRaises(CommandError):
            parse_call_arguments(parser, [], {})
        with self.assertRaises(CommandError):
            parse_call_arguments(parser, [], {"by_id": 3, "all": True})

    def test_option_string_form_maps_to_dest(self) -> None:
        class Odd(BaseCommand):
            def add_arguments(self, parser: CommandParser) -> None:
                parser.add_argument("--max-count", dest="limit", type=int, default=1)

            def handle(self, *args, **options):
                return None

        parser = Odd().create_parser("m", "odd")
        self.assertEqual(parse_call_arguments(parser, [], {"max_count": 5})["limit"], 5)
        self.assertEqual(parse_call_arguments(parser, [], {"limit": 6})["limit"], 6)


class MarkerTest(unittest.TestCase):
    def test_bare_and_called_forms_mark_the_class(self) -> None:
        @for_ai
        class A(BaseCommand):
            pass

        @for_ai(transition="approve", subject="plan_id")
        class B(BaseCommand):
            pass

        self.assertEqual(marker_of(A), Marked())
        self.assertEqual(marker_of(B), Tied("approve", SubjectArg("plan_id")))
        self.assertEqual(marker_of(B()), marker_of(B))  # an instance sees its class's mark

    def test_a_transition_without_a_subject_names_no_subject_argument(self) -> None:
        @for_ai(transition="new")
        class A(BaseCommand):
            pass

        self.assertEqual(marker_of(A), Tied("new", NoSubjectArg()))

    def test_reads_true_marks_a_command_that_only_reads(self) -> None:
        @for_ai(reads=True)
        class A(BaseCommand):
            pass

        self.assertEqual(marker_of(A), Reads())
        self.assertEqual(marker_of(A()), Reads())

    def test_reads_false_is_the_bare_mark(self) -> None:
        @for_ai(reads=False)
        class A(BaseCommand):
            pass

        self.assertEqual(marker_of(A), Marked())

    def test_reads_and_a_transition_together_are_a_type_error(self) -> None:
        for keywords in (
            {"transition": "approve"},
            {"transition": "approve", "subject": "plan_id"},
        ):
            with self.subTest(keywords=keywords):
                with self.assertRaises(TypeError):
                    for_ai(reads=True, **keywords)

    def test_reads_with_a_subject_but_no_transition_is_still_a_subject_without_transition(self) -> None:
        with self.assertRaises(ValueError):
            for_ai(reads=True, subject="x")

    def test_unmarked_class_is_unmarked(self) -> None:
        self.assertEqual(marker_of(Greeter), Unmarked())
        self.assertEqual(marker_of(Greeter()), Unmarked())

    def test_for_ai_refuses_a_function_and_a_subject_without_transition(self) -> None:
        with self.assertRaises(TypeError):
            for_ai(lambda: None)
        with self.assertRaises(ValueError):
            for_ai(subject="x")

    def test_ai_subjects_fold_the_records_by_id(self) -> None:
        ref = TransitionRef("V-1", "propose", None, "proposed", Fields.of({"title": "T"}))
        record = make_record([], call(invocation("propose"), Status.OK, ref))
        context = AiContext(DEFAULT_ACTOR, NoSubject(), (record,))
        self.assertEqual(list(context.subjects), ["V-1"])
        self.assertEqual(context.subjects["V-1"].state, "proposed")
        self.assertEqual(context.subjects["V-1"].last_kept.get("title"), "T")
        with self.assertRaises(TypeError):
            context.subjects["V-2"] = context.subjects["V-1"]  # type: ignore[index]
        self.assertEqual(AiContext(DEFAULT_ACTOR, NoSubject(), ()).subjects, {})

    def test_ai_subject_and_state_come_from_the_subject_the_run_acts_on(self) -> None:
        at = AiContext(DEFAULT_ACTOR, AtSubject("P-1", "draft"), ())
        self.assertEqual((at.subject, at.state), ("P-1", "draft"))
        new = AiContext(DEFAULT_ACTOR, AtSubject("P-2", None), ())
        self.assertEqual((new.subject, new.state), ("P-2", None))
        none = AiContext(DEFAULT_ACTOR, NoSubject(), ())
        self.assertIsNone(none.state)
        with self.assertRaises(RuntimeError):
            none.subject

    def test_ai_is_read_only_and_set_by_the_run(self) -> None:
        command = Greeter()
        with self.assertRaises(RuntimeError):
            command.ai
        context = AiContext(DEFAULT_ACTOR, AtSubject("P-1", "draft"), ())
        command.attach_ai(context)
        self.assertEqual(command.ai.state, "draft")
        with self.assertRaises(AttributeError):
            command.ai = context  # type: ignore[misc]
        with self.assertRaises(AttributeError):
            command.ai.state = "x"  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
