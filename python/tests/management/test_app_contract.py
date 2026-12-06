"""The contract of an app: hand-off, ``app_contract`` and ``contract_data``."""

import json
import unittest
from pathlib import Path

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Transition
from agentapp.infra.actor_env import ENV_VAR
from agentapp.management.base import Marked, Reads, SubjectArg, Unmarked
from agentapp.management.contract import (
    ActorRule,
    CommandLine,
    HumanOnly,
    Launch,
    Literal,
    NeedsArguments,
    NoCommand,
    NoLaunch,
    NoSuchCommand,
    NotDeclaredReads,
    Open,
    OptionParam,
    OtherCommand,
    PersonLine,
    ReadCommand,
    Slot,
    app_contract,
    command_line,
    hand_off,
    hand_off_for,
    hand_off_line,
    read_command,
)
from agentapp.management.envelope import contract_data
from agentapp.management.registry import (
    ArgumentSpec,
    CommandSpec,
    CreatesBy,
    FromArgument,
    TiedTo,
)
from tests.management.viewpoint_app import (
    HUMAN_ONLY_TRANSITIONS,
    LAUNCH,
    OPEN_TRANSITIONS,
    READ_COMMANDS,
    SUMMARY,
    builtins,
    contract,
    specs,
)

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN = frozenset({ActorKind.HUMAN})

GO_TRANSITION = Transition("go", (), "a", HUMAN)
GO = CommandSpec(
    "go", "go on", (
        ArgumentSpec("item", (), True, "the item", True, None),
        ArgumentSpec("why", ("--why",), True, "why", True, None),
        ArgumentSpec("loud", ("--loud",), False, "say it", False, None),
    ), TiedTo(GO_TRANSITION, CreatesBy(FromArgument("item"))),
)


class HandOffForTest(unittest.TestCase):
    def line(self) -> CommandLine:
        return command_line("go", None, {"go": GO})

    def test_an_actor_set_with_an_ai_is_open_and_keeps_its_actors(self) -> None:
        for kinds in (BOTH, {ActorKind.AI}):
            with self.subTest(kinds=sorted(k.value for k in kinds)):
                who = hand_off_for(kinds, self.line(), {"go": GO}, LAUNCH, "go")
                self.assertEqual(who, Open(frozenset(kinds)))

    def test_a_human_only_transition_gets_the_line_to_hand_over(self) -> None:
        who = hand_off_for(HUMAN, self.line(), {"go": GO}, LAUNCH, "go")
        self.assertEqual(who, HumanOnly(PersonLine(hand_off(self.line(), LAUNCH))))

    def test_without_a_launch_there_is_no_line(self) -> None:
        self.assertEqual(
            hand_off_for(HUMAN, self.line(), {"go": GO}, NoLaunch(), "go"), HumanOnly(NoLaunch())
        )

    def test_a_transition_no_command_takes_has_no_line_launch_or_not(self) -> None:
        line = command_line("ghost", None, {"go": GO})
        for launch in (LAUNCH, NoLaunch()):
            self.assertEqual(
                hand_off_for(HUMAN, line, {"go": GO}, launch, "ghost"), HumanOnly(NoCommand())
            )

    def test_the_actors_are_read_once(self) -> None:
        """A generator holds its kinds only for one pass; the answer must not depend on a second."""
        who = hand_off_for(iter([ActorKind.HUMAN]), self.line(), {"go": GO}, LAUNCH, "go")
        self.assertIsInstance(who, HumanOnly)
        who = hand_off_for(iter([ActorKind.AI, ActorKind.HUMAN]), self.line(), {"go": GO}, LAUNCH, "go")
        self.assertEqual(who, Open(BOTH))


class HandOffLineTest(unittest.TestCase):
    """The one decision whether a line can be handed to a person, whoever asks."""

    def line(self) -> CommandLine:
        return command_line("go", None, {"go": GO})

    def test_a_command_and_a_launch_give_the_line(self) -> None:
        self.assertEqual(
            hand_off_line(self.line(), {"go": GO}, LAUNCH, "go"),
            PersonLine(hand_off(self.line(), LAUNCH)),
        )

    def test_without_a_launch_or_a_command_it_says_why_there_is_no_line(self) -> None:
        self.assertEqual(hand_off_line(self.line(), {"go": GO}, NoLaunch(), "go"), NoLaunch())
        ghost = command_line("ghost", None, {"go": GO})
        for launch in (LAUNCH, NoLaunch()):
            self.assertEqual(hand_off_line(ghost, {"go": GO}, launch, "ghost"), NoCommand())

    def test_hand_off_for_is_this_answer_for_a_human_only_transition(self) -> None:
        self.assertEqual(
            hand_off_for(HUMAN, self.line(), {"go": GO}, LAUNCH, "go"),
            HumanOnly(hand_off_line(self.line(), {"go": GO}, LAUNCH, "go")),
        )


class ViewpointContractTest(unittest.TestCase):
    def test_states_and_transitions_are_in_work_order(self) -> None:
        c = contract()
        self.assertEqual(c.states, ("proposed", "active", "rejected", "revising", "retired"))
        self.assertEqual(
            [t.name for t in c.transitions],
            ["propose", "adopt", "reject", "revise", "retire", "decline"],
        )
        self.assertEqual((c.package, c.summary), ("viewpoint", SUMMARY))

    def test_a_transition_has_its_states_its_line_and_its_commands(self) -> None:
        by_name = {t.name: t for t in contract().transitions}
        adopt = by_name["adopt"]
        self.assertEqual((adopt.from_states, adopt.to_state), (("proposed", "revising"), "active"))
        self.assertEqual(adopt.taken_by, ("adopt",))
        self.assertEqual(adopt.line, command_line("adopt", None, specs()))
        self.assertIsNone(adopt.line.subject)
        self.assertEqual(by_name["propose"].from_states, ())

    def test_human_only_transitions_hand_a_line_over_when_launched(self) -> None:
        by_name = {t.name: t for t in contract().transitions}
        for name in HUMAN_ONLY_TRANSITIONS:
            with self.subTest(transition=name):
                self.assertEqual(
                    by_name[name].who,
                    HumanOnly(PersonLine(hand_off(by_name[name].line, LAUNCH))),
                )
        self.assertEqual(
            by_name["adopt"].who.hand_off.text,  # type: ignore[union-attr]
            f'cd /work/vp && {ENV_VAR}=human:"<name>" python3 -I /work/vp/manage.py '
            'adopt "<viewpoint_id>" --reason "<reason>"',
        )

    def test_without_a_launch_a_human_only_transition_has_no_line(self) -> None:
        for t in contract(NoLaunch()).transitions:
            if t.name in HUMAN_ONLY_TRANSITIONS:
                self.assertEqual(t.who, HumanOnly(NoLaunch()), t.name)
        self.assertEqual(contract(NoLaunch()).launch, NoLaunch())

    def test_transitions_an_ai_may_take_are_open_to_the_actors_of_the_machine(self) -> None:
        from viewpoint.machine import MACHINE

        by_name = {t.name: t for t in contract().transitions}
        for name in OPEN_TRANSITIONS:
            with self.subTest(transition=name):
                transition = MACHINE.find(name)
                assert transition is not None
                self.assertEqual(by_name[name].who, Open(transition.actors))
                self.assertEqual(by_name[name].who, Open(BOTH))

    def test_the_read_commands_are_the_other_commands_in_name_order(self) -> None:
        others = contract().others
        self.assertEqual([o.name for o in others], sorted(READ_COMMANDS))
        by_name = {o.name: o for o in others}
        self.assertEqual(by_name["list"].help, specs()["list"].help)
        self.assertEqual(by_name["list"].line.words, ())
        self.assertEqual(
            [(p.name, p.required) for p in by_name["list"].line.params], [("state", False)]
        )
        self.assertEqual(by_name["show"].line.words[0], Slot("viewpoint_id"))

    def test_the_actor_forms_come_from_actor_text(self) -> None:
        self.assertEqual(
            contract().actor, ActorRule(ENV_VAR, "ai:<agent name>", "human:<name>")
        )

    def test_a_command_with_no_transition_is_an_other_whatever_it_takes(self) -> None:
        peek = CommandSpec(
            "peek", "look", (ArgumentSpec("how", ("--how",), True, "how", True, None),),
            Unmarked(),
        )
        machine = Machine(("a",), (Transition("go", (), "a", HUMAN),))
        c = app_contract("tiny", "tiny app", machine, {"go": GO, "peek": peek}, {}, NoLaunch())
        (other,) = c.others
        self.assertIsInstance(other, OtherCommand)
        self.assertEqual(other.name, "peek")
        self.assertEqual(other.line.words, (Literal("--how"), Slot("how")))
        self.assertIsInstance(other.line.params[0], OptionParam)
        (entry,) = c.transitions
        self.assertEqual((entry.taken_by, entry.who), (("go",), HumanOnly(NoLaunch())))

    def test_a_transition_no_command_takes_is_listed_with_no_command(self) -> None:
        machine = Machine(("a",), (Transition("ghost", (), "a", HUMAN),))
        (entry,) = app_contract("tiny", "tiny", machine, {}, {}, LAUNCH).transitions
        self.assertEqual((entry.taken_by, entry.who), ((), HumanOnly(NoCommand())))
        self.assertEqual(entry.line, CommandLine("ghost", None, (), ()))

    def test_commands_of_one_transition_are_all_listed_the_first_by_name_gives_the_line(self) -> None:
        other = CommandSpec("also", "again", GO.arguments, GO.role)
        machine = Machine(("a",), (Transition("go", (), "a", HUMAN),))
        (entry,) = app_contract(
            "tiny", "tiny", machine, {"go": GO, "also": other}, {}, LAUNCH
        ).transitions
        self.assertEqual(entry.taken_by, ("also", "go"))
        self.assertEqual(entry.line.name, "also")


class ContractDataTest(unittest.TestCase):
    def test_the_data_is_plain_json(self) -> None:
        data = contract_data(contract())
        self.assertEqual(json.loads(json.dumps(data)), data)
        self.assertEqual(
            set(data),
            {"package", "summary", "states", "transitions", "others", "actor", "launch"},
        )

    def test_a_transition_has_its_words_params_commands_and_who(self) -> None:
        rows = {r["transition"]: r for r in contract_data(contract())["transitions"]}
        adopt = rows["adopt"]
        self.assertEqual(adopt["from"], ["proposed", "revising"])
        self.assertEqual(adopt["to"], "active")
        self.assertEqual(adopt["argv"], ["adopt", {"slot": "viewpoint_id"}, "--reason", {"slot": "reason"}])
        self.assertEqual(adopt["taken_by"], ["adopt"])
        self.assertEqual([p["name"] for p in adopt["params"]], ["viewpoint_id", "reason"])
        self.assertEqual(adopt["who"]["kind"], "human_only")
        self.assertEqual(adopt["who"]["hand_off"]["kind"], "person_line")
        self.assertIn('adopt "<viewpoint_id>"', adopt["who"]["hand_off"]["text"])
        self.assertEqual(rows["propose"]["who"], {"kind": "open", "actors": ["ai", "human"]})

    def test_who_says_no_launch_and_no_command(self) -> None:
        rows = {r["transition"]: r for r in contract_data(contract(NoLaunch()))["transitions"]}
        self.assertEqual(
            rows["adopt"]["who"], {"kind": "human_only", "hand_off": {"kind": "no_launch"}}
        )
        machine = Machine(("a",), (Transition("ghost", (), "a", HUMAN),))
        (row,) = contract_data(app_contract("t", "t", machine, {}, {}, LAUNCH))["transitions"]
        self.assertEqual(row["who"], {"kind": "human_only", "hand_off": {"kind": "no_command"}})

    def test_others_actor_and_launch(self) -> None:
        data = contract_data(contract())
        self.assertEqual([o["name"] for o in data["others"]], sorted(READ_COMMANDS))
        self.assertEqual(
            data["actor"],
            {"env_var": ENV_VAR, "ai_form": "ai:<agent name>", "human_form": "human:<name>"},
        )
        self.assertEqual(data["launch"], {"entry": "/work/vp/manage.py", "root": "/work/vp"})
        self.assertNotIn("builtin_reads", data)  # the guide describes the app, not the framework
        self.assertIsNone(contract_data(contract(NoLaunch()))["launch"])
        self.assertEqual(
            contract_data(contract(Launch(Path("/a/m.py"), Path("/a"))))["launch"],
            {"entry": "/a/m.py", "root": "/a"},
        )


def reads_spec(name: str, arguments: tuple[ArgumentSpec, ...] = ()) -> CommandSpec:
    return CommandSpec(name, f"{name} help", arguments, Reads())


REQUIRED = (ArgumentSpec("key", (), True, "the key", True, None),)
OPTIONAL = (ArgumentSpec("limit", ("--limit",), False, "how many", True, None),)
FLAG = (ArgumentSpec("yes", ("--yes",), True, "confirm", False, None),)


def mixed_contract():  # type: ignore[no-untyped-def]
    """An app with every kind of command that takes no transition, and one that takes one."""
    specs = {
        "peek": reads_spec("peek"),
        "page": reads_spec("page", OPTIONAL),
        "lookup": reads_spec("lookup", REQUIRED),
        "confirm": reads_spec("confirm", FLAG),
        "plain": CommandSpec("plain", "", (), Unmarked()),
        "marked": CommandSpec("marked", "", (), Marked()),
        "go": GO,
    }
    machine = Machine(("a",), (GO_TRANSITION,))
    return app_contract("tiny", "tiny", machine, specs, builtins(), LAUNCH)


class ReadCommandTest(unittest.TestCase):
    def test_the_others_say_which_command_reads_and_which_do_not(self) -> None:
        others = mixed_contract().others
        self.assertEqual(
            [(o.name, type(o)) for o in others],
            [
                ("confirm", ReadCommand), ("lookup", ReadCommand), ("marked", OtherCommand),
                ("page", ReadCommand), ("peek", ReadCommand), ("plain", OtherCommand),
            ],
        )
        self.assertEqual(others[3].line.params[0].name, "limit")

    def test_a_command_tied_to_a_transition_is_listed_with_its_transition_only(self) -> None:
        c = mixed_contract()
        self.assertNotIn("go", [o.name for o in c.others])
        self.assertEqual([t.taken_by for t in c.transitions], [("go",)])

    def test_the_built_ins_that_read_are_the_built_in_reads(self) -> None:
        reads = contract().builtin_reads
        self.assertEqual([r.name for r in reads], ["audit", "guide", "schema", "status"])
        self.assertTrue(all(isinstance(r, ReadCommand) for r in reads))
        by_name = {r.name: r for r in reads}
        self.assertEqual(by_name["status"].line.words, ())
        self.assertEqual(by_name["audit"].line.words, (Slot("action"),))
        self.assertEqual(by_name["guide"].help, builtins()["guide"].help)

    def test_an_app_that_is_given_no_built_ins_has_no_built_in_reads(self) -> None:
        machine = Machine(("a",), (GO_TRANSITION,))
        self.assertEqual(app_contract("t", "t", machine, {}, {}, LAUNCH).builtin_reads, ())

    def test_read_command_gives_a_command_that_says_it_reads_and_needs_no_arguments(self) -> None:
        c = mixed_contract()
        for name in ("peek", "page", "status", "guide", "schema"):
            with self.subTest(command=name):
                found = read_command(c, name)
                self.assertIsInstance(found, ReadCommand)
                self.assertEqual(found.name, name)  # type: ignore[union-attr]
        peek = next(o for o in c.others if o.name == "peek")
        self.assertEqual(read_command(c, "peek"), peek)
        status = next(r for r in c.builtin_reads if r.name == "status")
        self.assertEqual(read_command(c, "status"), status)

    def test_read_command_says_why_a_command_cannot_be_run_by_a_hook(self) -> None:
        c = mixed_contract()
        self.assertEqual(read_command(c, "nope"), NoSuchCommand("nope"))
        self.assertEqual(read_command(c, "init"), NoSuchCommand("init"))  # a built-in that does not read
        self.assertEqual(read_command(c, "go"), NoSuchCommand("go"))  # a transition's command is not one of the others
        self.assertEqual(read_command(c, "plain"), NotDeclaredReads("plain"))
        self.assertEqual(read_command(c, "marked"), NotDeclaredReads("marked"))
        self.assertEqual(read_command(c, "lookup"), NeedsArguments("lookup", ("key",)))
        self.assertEqual(read_command(c, "confirm"), NeedsArguments("confirm", ("yes",)))
        self.assertEqual(read_command(c, "audit"), NeedsArguments("audit", ("action",)))

    def test_the_guide_says_for_each_other_command_whether_it_reads(self) -> None:
        rows = {r["name"]: r for r in contract_data(mixed_contract())["others"]}
        self.assertEqual(
            {name: row["reads"] for name, row in rows.items()},
            {"confirm": True, "lookup": True, "marked": False, "page": True, "peek": True, "plain": False},
        )
        for row in contract_data(contract())["others"]:
            self.assertIs(row["reads"], False, row["name"])
        self.assertEqual(
            set(rows["peek"]), {"name", "help", "argv", "params", "reads"}
        )


if __name__ == "__main__":
    unittest.main()
