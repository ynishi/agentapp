"""V-4: stdout is one JSON object for every status; the exit code follows the status."""

import json
import unittest

from agentapp.management import call_command, use_app
from agentapp.management.base import UNSUPPORTED_OPTIONS, CommandError, unsupported_flag
from tests.runapps import RunAppCase

KEYS = {"status", "command", "actor", "text", "data", "state", "next", "error", "record"}


class StatusTest(RunAppCase):
    def each_status(self) -> list[tuple[str, int, str]]:
        self.cli("new", "P-1")
        self.cli("propose", "P-1")
        runs = {
            "ok": ("noisy",),
            "refused": ("approve", "P-1"),
            "failed": ("fail",),
            "unusable": ("boom",),
        }
        return [(status, *self._code_and_out(words)) for status, words in runs.items()]

    def _code_and_out(self, words: tuple[str, ...]) -> tuple[int, str]:
        result = self.cli(*words)
        return result.code, result.out

    def test_stdout_is_exactly_one_json_object_for_every_status(self) -> None:
        for status, _, out in self.each_status():
            envelope = json.loads(out)  # the whole of stdout, nothing before or after
            self.assertEqual(out.count("\n"), 1, status)
            self.assertEqual(set(envelope), KEYS, status)
            self.assertEqual(envelope["status"], status)

    def test_the_exit_code_follows_the_status(self) -> None:
        codes = {status: code for status, code, _ in self.each_status()}
        self.assertEqual(codes, {"ok": 0, "refused": 1, "failed": 3, "unusable": 2})

    def test_a_command_error_without_a_returncode_exits_1(self) -> None:
        self.add_command("fail1", (
            "from agentapp.management.base import BaseCommand, CommandError\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        raise CommandError('plain')\n"
        ))
        result = self.cli("fail1")
        self.assertEqual((result.code, result.envelope["error"]["what"]), (1, "plain"))
        self.assertIn("CommandError: plain", result.err)

    def test_what_a_command_prints_does_not_reach_stdout_outside_the_envelope(self) -> None:
        result = self.cli("noisy")
        self.assertEqual(result.envelope["text"], "written\nprinted\n")
        self.assertTrue(result.out.startswith('{"') and result.out.count("\n") == 1)

    def test_the_envelope_carries_the_command_actor_and_record(self) -> None:
        envelope = self.cli("hello").envelope
        self.assertEqual(
            (envelope["command"], envelope["actor"], envelope["record"], envelope["error"]),
            ("hello", "ai:bot", 1, None),
        )

    def test_what_a_command_wrote_before_it_failed_is_kept_in_text(self) -> None:
        self.add_command("half", (
            "from agentapp.management.base import BaseCommand, CommandError\n"
            "class Command(BaseCommand):\n"
            "    def handle(self, *args, **options):\n"
            "        self.stdout.write('step one done')\n"
            "        print('printed too')\n"
            "        raise CommandError('step two failed', returncode=4)\n"
        ))
        result = self.cli("half")
        self.assertEqual(
            (result.code, result.envelope["status"], result.envelope["text"]),
            (4, "failed", "step one done\nprinted too\n"),
        )
        self.assertEqual(result.out.count("\n"), 1)

    def test_a_failure_carries_what_why_fix_and_dont(self) -> None:
        error = self.cli("fail").envelope["error"]
        self.assertEqual(set(error), {"what", "why", "fix", "dont"})
        self.assertEqual(error["what"], "nope")


class TextAndDataTest(RunAppCase):
    def test_text_comes_from_stdout_write(self) -> None:
        self.assertEqual(self.cli("hello").envelope["text"], "hello\n")

    def test_text_comes_from_a_returned_str(self) -> None:
        envelope = self.cli("returns_text").envelope
        self.assertEqual((envelope["text"], envelope["data"]), ("from return\n", {}))

    def test_written_text_and_a_returned_str_are_both_kept_and_an_empty_str_adds_nothing(self) -> None:
        self.assertEqual(self.cli("returns_empty").envelope["text"], "w\n")

    def test_a_dict_goes_to_data_only_for_a_marked_command(self) -> None:
        envelope = self.cli("returns_dict_marked").envelope
        self.assertEqual((envelope["status"], envelope["data"], envelope["text"]), ("ok", {"a": 1}, ""))

    def test_an_unmarked_dict_is_unusable_with_the_fix_add_for_ai(self) -> None:
        result = self.cli("returns_dict")
        self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))
        self.assertIn("@for_ai", result.envelope["error"]["fix"])
        self.assertEqual(len(self.ledger.stored), 1)

    def test_an_unmarked_non_str_value_is_unusable(self) -> None:
        result = self.cli("returns_int")
        self.assertEqual(result.envelope["status"], "unusable")
        self.assertIn("int", result.envelope["error"]["why"])

    def test_options_reach_handle_as_in_django(self) -> None:
        self.assertEqual(self.cli("echo", "hi", "--loud").envelope["text"], "hi!\nhi\n")


class UnsupportedTest(RunAppCase):
    def test_an_option_the_framework_does_not_have_is_unusable_and_says_so(self) -> None:
        result = self.cli("hello", "--settings=x")
        self.assertEqual(result.envelope["status"], "unusable")
        self.assertIn("not supported", result.envelope["error"]["why"])

    def test_every_unsupported_option_is_refused_on_the_command_line_with_its_flag(self) -> None:
        for option in UNSUPPORTED_OPTIONS:
            flag = unsupported_flag(option)
            for token in (flag, f"{flag}=x"):
                with self.subTest(token=token):
                    error = self.cli("hello", token).envelope["error"]
                    self.assertEqual(error["why"], f"{flag} is not supported by this framework")

    def test_every_unsupported_option_is_refused_from_code_with_its_name(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            for option in UNSUPPORTED_OPTIONS:
                with self.subTest(option=option):
                    with self.assertRaises(CommandError) as raised:
                        call_command("hello", **{option: "x"})
                    self.assertEqual(
                        str(raised.exception), f"Error: {option} is not supported by this framework"
                    )

    def test_an_unsupported_option_from_code_is_refused_in_its_dash_and_flag_forms(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            for option in UNSUPPORTED_OPTIONS:
                flag = unsupported_flag(option)
                dashed = option.replace("_", "-")
                for args, options, shown in (((), {dashed: "x"}, dashed), ((flag,), {}, flag)):
                    with self.subTest(shown=shown):
                        with self.assertRaises(CommandError) as raised:
                            call_command("hello", *args, **options)
                        self.assertEqual(
                            str(raised.exception), f"Error: {shown} is not supported by this framework"
                        )

    def test_a_flag_after_the_double_dash_is_a_positional_value_not_refused(self) -> None:
        result = self.cli("echo", "--", "--settings")
        self.assertEqual((result.code, result.envelope["status"]), (0, "ok"))
        self.assertEqual(result.envelope["text"], "--settings\n--settings\n")

    def test_a_positional_value_that_reads_like_an_option_name_is_not_refused(self) -> None:
        for value in ("settings", "pythonpath", "skip_checks", "skip-checks"):
            with self.subTest(value=value):
                result = self.cli("echo", value)
                self.assertEqual((result.code, result.envelope["status"]), (0, "ok"))
                self.assertEqual(result.envelope["data"], {})
                self.assertEqual(result.envelope["text"], f"{value}\n{value}\n")

    def test_help_lists_the_four_sentences_then_the_commands(self) -> None:
        out = self.cli("--help").out
        self.assertIn("one JSON object", out)
        self.assertIn("Import from agentapp.management.base", out)
        self.assertIn("one app", out)
        self.assertLess(out.index("  new "), out.index("  propose "))  # machine order
        self.assertLess(out.index("  approve "), out.index("  boom "))
        self.assertLess(out.index("  hello "), out.index("  audit "))  # built-ins last
        self.assertEqual(self.cli().out, out)  # no arguments: the same help

    def test_a_built_in_command_runs_through_the_same_path(self) -> None:
        result = self.cli("status")
        self.assertEqual((result.code, result.envelope["status"]), (0, "ok"))


if __name__ == "__main__":
    unittest.main()
