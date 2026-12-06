"""The form of a command: ``command_line`` from a spec, and ``hand_off`` for a person."""

import shlex
import unittest
from pathlib import Path

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Transition
from agentapp.infra.actor_env import ENV_VAR
from agentapp.management.base import NoSubjectArg, SubjectArg
from agentapp.management.contract import (
    CommandLine,
    Launch,
    Literal,
    OptionParam,
    Positional,
    Slot,
    SubjectWord,
    command_line,
    hand_off,
)
from agentapp.management.registry import ArgumentSpec, CommandSpec, MovesBy, TiedTo


def positional(dest: str, required: bool = True, choices: tuple[str, ...] | None = None) -> ArgumentSpec:
    return ArgumentSpec(dest, (), required, f"the {dest}", True, choices)


def option(
    dest: str,
    required: bool = True,
    takes_value: bool = True,
    choices: tuple[str, ...] | None = None,
) -> ArgumentSpec:
    flag = "--" + dest.replace("_", "-")
    return ArgumentSpec(dest, (flag,), required, f"the {dest}", takes_value, choices)


def command(
    name: str, transition: str, subject_arg: str | None, *arguments: ArgumentSpec
) -> CommandSpec:
    subject = NoSubjectArg() if subject_arg is None else SubjectArg(subject_arg)
    taken = Transition(transition, ("a",), "b", frozenset({ActorKind.AI}))
    return CommandSpec(name, "", arguments, TiedTo(taken, MovesBy(subject)))


def specs(*found: CommandSpec) -> dict[str, CommandSpec]:
    return {s.name: s for s in found}


ADOPT = command("adopt", "adopt", "viewpoint_id", positional("viewpoint_id"), option("reason"))


class CommandLineTest(unittest.TestCase):
    def test_a_positional_subject_is_a_subject_word(self) -> None:
        line = command_line("adopt", "V-1", specs(ADOPT))
        self.assertEqual(line.name, "adopt")
        self.assertEqual(line.subject, "V-1")
        self.assertEqual(
            line.words, (SubjectWord("V-1"), Literal("--reason"), Slot("reason"))
        )
        self.assertEqual(line.command, "adopt V-1")

    def test_with_no_subject_the_subject_argument_is_a_slot(self) -> None:
        line = command_line("adopt", None, specs(ADOPT))
        self.assertEqual(line.words, (Slot("viewpoint_id"), Literal("--reason"), Slot("reason")))
        self.assertEqual((line.subject, line.command), (None, "adopt"))

    def test_params_describe_every_argument_in_declaration_order(self) -> None:
        line = command_line("adopt", "V-1", specs(ADOPT))
        self.assertEqual(line.params, (
            Positional("viewpoint_id", True, "the viewpoint_id", None),
            OptionParam("reason", "--reason", True, True, "the reason", None),
        ))

    def test_a_required_option_that_takes_no_value_is_its_flag_alone(self) -> None:
        spec = command("go", "go", "plan_id", positional("plan_id"), option("yes", takes_value=False))
        line = command_line("go", "P-1", specs(spec))
        self.assertEqual(line.words, (SubjectWord("P-1"), Literal("--yes")))
        self.assertEqual(line.params[1], OptionParam("yes", "--yes", True, False, "the yes", None))

    def test_an_argument_that_is_not_required_is_in_params_only(self) -> None:
        spec = command(
            "go", "go", "plan_id", positional("plan_id"), positional("note", required=False),
            option("mode", required=False), option("force", required=False, takes_value=False),
        )
        line = command_line("go", "P-1", specs(spec))
        self.assertEqual(line.words, (SubjectWord("P-1"),))
        self.assertEqual([p.name for p in line.params], ["plan_id", "note", "mode", "force"])
        self.assertEqual([p.required for p in line.params], [True, False, False, False])

    def test_choices_are_kept_in_params_and_do_not_change_the_words(self) -> None:
        spec = command(
            "go", "go", "plan_id", positional("plan_id"),
            option("mode", choices=("fast", "slow")), positional("kind", choices=("a", "b")),
        )
        line = command_line("go", "P-1", specs(spec))
        by_name = {p.name: p for p in line.params}
        self.assertEqual(by_name["mode"].choices, ("fast", "slow"))
        self.assertEqual(by_name["kind"].choices, ("a", "b"))
        self.assertIsNone(by_name["plan_id"].choices)
        self.assertEqual(
            line.words,
            (SubjectWord("P-1"), Slot("kind"), Literal("--mode"), Slot("mode")),
        )

    def test_positionals_come_before_options_whatever_the_declaration_order(self) -> None:
        spec = command("go", "go", "plan_id", option("check"), positional("plan_id"), positional("title"))
        line = command_line("go", "P-1", specs(spec))
        self.assertEqual(
            line.words, (SubjectWord("P-1"), Slot("title"), Literal("--check"), Slot("check"))
        )

    def test_a_subject_argument_that_is_an_option(self) -> None:
        spec = command("go", "go", "plan", option("plan"), option("reason"))
        with_subject = command_line("go", "P-1", specs(spec))
        self.assertEqual(
            with_subject.words,
            (Literal("--plan"), SubjectWord("P-1"), Literal("--reason"), Slot("reason")),
        )
        self.assertEqual(with_subject.command, "go P-1")
        without = command_line("go", None, specs(spec))
        self.assertEqual(
            without.words, (Literal("--plan"), Slot("plan"), Literal("--reason"), Slot("reason"))
        )

    def test_an_optional_subject_argument_is_given_when_the_subject_is_known(self) -> None:
        spec = command("go", "go", "plan", option("plan", required=False))
        self.assertEqual(
            command_line("go", "P-1", specs(spec)).words, (Literal("--plan"), SubjectWord("P-1"))
        )
        self.assertEqual(command_line("go", None, specs(spec)).words, ())

    def test_a_transition_no_command_takes_is_named_as_it_is(self) -> None:
        line = command_line("ghost", "P-1", specs(ADOPT))
        self.assertEqual(line, CommandLine("ghost", None, (), ()))
        self.assertEqual(line.command, "ghost")

    def test_a_command_without_a_subject_argument_drops_the_subject(self) -> None:
        spec = command("spawn", "new", None, option("title"))
        line = command_line("new", "S-1", specs(spec))
        self.assertEqual((line.subject, line.command), (None, "spawn"))
        self.assertEqual(line.words, (Literal("--title"), Slot("title")))

    def test_the_first_command_by_name_takes_the_transition(self) -> None:
        later = command("zeta", "go", "plan_id", positional("plan_id"))
        first = command("alpha", "go", "plan_id", positional("plan_id"), option("why"))
        self.assertEqual(command_line("go", "P-1", specs(later, first)).name, "alpha")

    def test_a_subject_that_looks_like_a_flag_or_a_choice_is_still_the_one_subject_word(self) -> None:
        spec = command(
            "go", "go", "plan_id", positional("plan_id"), option("reason"),
            option("mode", choices=("fast", "slow")),
        )
        for value in ("--reason", "fast", "--mode", "<reason>"):
            with self.subTest(subject=value):
                line = command_line("go", value, specs(spec))
                found = [w for w in line.words if isinstance(w, SubjectWord)]
                self.assertEqual(found, [SubjectWord(value)])
                self.assertEqual(line.words[0], SubjectWord(value))
                self.assertIn(Literal("--reason"), line.words)
                self.assertIn(Slot("reason"), line.words)
                self.assertEqual(line.subject, value)


class CommandLineInvariantTest(unittest.TestCase):
    def test_a_subject_needs_exactly_one_subject_word_of_its_value(self) -> None:
        CommandLine("go", "P-1", (SubjectWord("P-1"),), ())  # fine
        for words in (
            (),
            (SubjectWord("P-1"), SubjectWord("P-1")),
            (SubjectWord("P-2"),),
            (Literal("P-1"),),
            (Slot("plan_id"),),
        ):
            with self.subTest(words=words):
                with self.assertRaises(ValueError):
                    CommandLine("go", "P-1", words, ())

    def test_no_subject_means_no_subject_word(self) -> None:
        CommandLine("go", None, (Slot("plan_id"), Literal("--x")), ())  # fine
        with self.assertRaises(ValueError):
            CommandLine("go", None, (SubjectWord("P-1"),), ())


class HandOffTest(unittest.TestCase):
    launch = Launch(Path("/work/app/manage.py"), Path("/work/app"))

    def test_one_line_that_runs_from_the_root_as_a_human_to_be_named(self) -> None:
        line = command_line("adopt", "V-1", specs(ADOPT))
        self.assertEqual(
            hand_off(line, self.launch),
            f'cd /work/app && {ENV_VAR}=human:"<name>" python3 -I /work/app/manage.py '
            'adopt V-1 --reason "<reason>"',
        )

    def test_a_slot_is_quoted_so_a_value_with_spaces_stays_one_argument(self) -> None:
        line = command_line("adopt", "V-1", specs(ADOPT))
        text = hand_off(line, self.launch)
        self.assertTrue(text.endswith(' adopt V-1 --reason "<reason>"'), text)
        filled = text.replace("<reason>", "two words")
        _, _, after = filled.partition(" && ")
        argv = shlex.split(after)
        self.assertEqual(argv[-2:], ["--reason", "two words"])
        self.assertEqual(argv[0], f"{ENV_VAR}=human:<name>")

    def test_a_value_with_a_space_or_a_brace_is_quoted(self) -> None:
        line = CommandLine(
            "go", "my plan", (SubjectWord("my plan"), Literal("--note"), Literal("{x}")), ()
        )
        self.assertTrue(
            hand_off(line, self.launch).endswith(" go 'my plan' --note '{x}'"),
            hand_off(line, self.launch),
        )

    def test_a_subject_that_would_end_the_command_is_quoted(self) -> None:
        line = CommandLine("go", "x; rm -rf y", (SubjectWord("x; rm -rf y"),), ())
        self.assertTrue(hand_off(line, self.launch).endswith(" go 'x; rm -rf y'"))

    def test_the_root_and_the_entry_are_quoted(self) -> None:
        launch = Launch(Path("/my work/app/manage.py"), Path("/my work/app"))
        text = hand_off(CommandLine("go", None, (), ()), launch)
        self.assertTrue(text.startswith("cd '/my work/app' && "), text)
        self.assertIn(" python3 -I '/my work/app/manage.py' go", text)

    def test_the_environment_variable_is_set_for_the_command_only(self) -> None:
        text = hand_off(CommandLine("go", None, (), ()), self.launch)
        _, _, after = text.partition(" && ")
        self.assertTrue(after.startswith(f'{ENV_VAR}=human:"<name>" python3'), text)


if __name__ == "__main__":
    unittest.main()
