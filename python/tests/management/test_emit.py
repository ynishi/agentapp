"""emit: the skill, the AGENTS.md section and the hook, rendered from an app's contract."""

import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

from agentapp.domain.actor import ActorKind, actor_text
from agentapp.domain.machine import Machine, Transition
from agentapp.management import emit as emit_module
from agentapp.domain.outcome import ErrorInfo
from agentapp.management.base import Reads, SubjectArg, Unmarked
from agentapp.management.contract import (
    AppContract,
    HumanOnly,
    Launch,
    Launched,
    NeedsArguments,
    NoCommand,
    NoLaunch,
    NoSuchCommand,
    NotDeclaredReads,
    PersonLine,
    ReadCommand,
    app_contract,
    read_command,
)
from agentapp.management.emit import (
    DEFAULT_MAX_CHARS,
    EVENTS,
    HOOK_TIMEOUT,
    MIN_MAX_CHARS,
    SETTINGS_TIMEOUT,
    TARGETS,
    TRUNCATED,
    AgentsRequest,
    AnySource,
    BadSessionMatcher,
    NotAChoice,
    CannotRun,
    Context,
    ContextNeedsRun,
    Guard,
    GuardTakesNoOptions,
    HookCommand,
    HookEventName,
    HookOptionWithoutHook,
    HookRules,
    MaxCharsTooSmall,
    NoLaunchForContext,
    NoSettings,
    PromptSubmit,
    PromptTakesNoMatcher,
    Rendered,
    SessionSource,
    SessionStartOn,
    SettingsFragment,
    SkillRequest,
    Sources,
    Target,
    _body,
    emit_request,
    event_name,
    hand_off_reason,
    hook_rules,
    matcher_text,
    passes_source,
    problem_info,
    render_agents,
    render_hook,
    render_skill,
)
from agentapp.management.envelope import envelope_fields
from agentapp.management.registry import ArgumentSpec, CommandSpec, MovesBy, TiedTo
from tests.management.viewpoint_app import (
    HUMAN_ONLY_TRANSITIONS,
    LAUNCH,
    READ_COMMANDS,
    SUMMARY,
    builtins,
    contract,
)

HUMAN = frozenset({ActorKind.HUMAN})


def person_lines(c: Any) -> dict[str, str]:
    lines = {}
    for t in c.transitions:
        if isinstance(t.who, HumanOnly) and isinstance(t.who.hand_off, PersonLine):
            lines[t.name] = t.who.hand_off.text
    return lines


def frontmatter(content: str) -> dict[str, str]:
    match = re.match(r"---\n(.*?)\n---\n\n", content, re.S)
    assert match is not None, content[:200]
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(": ")
        fields[key] = value
    return fields


class PurityTest(unittest.TestCase):
    def test_emit_imports_nothing_that_reaches_the_file_system_the_environment_or_the_clock(self) -> None:
        source = Path(emit_module.__file__).read_text()
        names: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        forbidden = {"os", "sys", "time", "datetime", "pathlib", "subprocess", "tempfile", "shutil", "io"}
        self.assertEqual(names & forbidden, set())


class SkillTest(unittest.TestCase):
    def test_the_frontmatter_has_a_name_and_a_description_and_nothing_else(self) -> None:
        rendered = render_skill(contract())
        self.assertEqual(rendered.filename, "SKILL.md")
        fields = frontmatter(rendered.content)
        self.assertEqual(list(fields), ["name", "description"])
        self.assertEqual(fields["name"], "viewpoint")
        description = json.loads(fields["description"])
        self.assertEqual(description, f"Use when working with the viewpoint app: {SUMMARY}")
        self.assertLessEqual(len(description), 1024)

    def test_the_name_is_lowercase_letters_digits_and_hyphens_up_to_64(self) -> None:
        for package, name in (("My_App.X", "my-app-x"), ("a" * 80, "a" * 64), ("plan", "plan")):
            with self.subTest(package=package):
                c = app_contract(package, "s", Machine((), ()), {}, {}, NoLaunch())
                fields = frontmatter(render_skill(c).content)
                self.assertEqual(fields["name"], name)
                self.assertRegex(fields["name"], r"^[a-z0-9-]{1,64}$")

    def test_a_long_summary_is_cut_so_the_description_stays_within_1024(self) -> None:
        c = app_contract("plan", "word " * 400, Machine((), ()), {}, {}, NoLaunch())
        description = json.loads(frontmatter(render_skill(c).content)["description"])
        self.assertEqual(len(description), 1024)
        self.assertTrue(description.startswith("Use when working with the plan app: word"))

    def test_the_description_with_a_colon_is_a_quoted_scalar(self) -> None:
        raw = frontmatter(render_skill(contract()).content)["description"]
        self.assertTrue(raw.startswith('"') and raw.endswith('"'), raw)

    def test_the_body_has_the_actor_line_and_every_hand_off_line_verbatim(self) -> None:
        c = contract()
        content = render_skill(c).content
        self.assertIn("AGENTAPP_ACTOR=ai:<agent name>", content)
        self.assertIn("Never claim `human:<name>`", content)
        lines = person_lines(c)
        self.assertEqual(set(lines), set(HUMAN_ONLY_TRANSITIONS))
        for name, text in lines.items():
            with self.subTest(transition=name):
                self.assertIn(text, content)

    def test_the_body_has_the_table_the_other_commands_and_the_rules_for_reading(self) -> None:
        content = render_skill(contract()).content
        self.assertIn("| transition | from | to | who | command |", content)
        self.assertIn("| propose | (new) | proposed | ai or human |", content)
        self.assertIn("| adopt | proposed, revising | active | human only | `adopt \"<viewpoint_id>\" --reason \"<reason>\"` |", content)
        for name in READ_COMMANDS:
            self.assertIn(f"`{name}", content)
        self.assertIn('`list [--state "<state>"]`', content)
        self.assertIn("Do not read the ledger file yourself", content)
        self.assertIn("one JSON object", content)
        self.assertIn("python3 -I /work/vp/manage.py <command>", content)

    def test_without_a_launch_the_body_says_no_line_can_be_given(self) -> None:
        content = render_skill(contract(NoLaunch())).content
        self.assertIn("no line is available", content)
        self.assertIn('adopt "<viewpoint_id>" --reason "<reason>"', content)
        self.assertNotIn("cd /work/vp", content)

    def test_an_app_with_no_human_step_or_other_command_says_so(self) -> None:
        machine = Machine(("a",), (Transition("go", (), "a", frozenset(ActorKind)),))
        content = render_skill(app_contract("tiny", "tiny", machine, {}, {}, NoLaunch())).content
        self.assertIn("There are none: every transition is open to you.", content)
        self.assertIn("(no command yet)", content)
        self.assertIn("no commands besides its transitions", content)

    def test_the_output_paragraph_names_every_field_of_the_envelope(self) -> None:
        content = render_skill(contract()).content
        output = content.split("### Output\n\n", 1)[1]
        for note in envelope_fields():
            self.assertIn(f"`{note.name}`", output)
        self.assertIn("`command` (the command that ran)", output)
        self.assertIn("`error` (what went wrong, with `fix` and `dont`)", output)
        self.assertTrue(output.rstrip().endswith("Read `status` and `next` before you decide what to do."))

    def test_with_no_field_to_read_first_the_paragraph_has_no_read_sentence(self) -> None:
        notes = tuple(replace(n, read_first=False) for n in envelope_fields())
        paragraph = emit_module._output_paragraph(notes)
        self.assertTrue(paragraph.startswith("Each run prints one JSON object: "))
        self.assertNotIn("Read ", paragraph)

    def test_the_notes_say_where_it_goes_and_how_to_take_the_content(self) -> None:
        notes = render_skill(contract()).notes
        self.assertIn(".claude/skills/viewpoint/SKILL.md", notes)
        self.assertIn("jq -r .data.content", notes)


class AgentsTest(unittest.TestCase):
    def test_the_section_starts_with_the_package_heading_and_shares_the_body(self) -> None:
        c = contract()
        rendered = render_agents(c)
        self.assertTrue(rendered.content.startswith("## viewpoint\n"))
        self.assertEqual(rendered.content, f"## viewpoint\n\n{_body(c)}")
        self.assertTrue(render_skill(c).content.endswith(_body(c)))
        self.assertIn("AGENTS.md", rendered.notes)
        self.assertIn("jq -r .data.content", rendered.notes)

    def test_every_hand_off_line_is_in_the_section(self) -> None:
        c = contract()
        for text in person_lines(c).values():
            self.assertIn(text, render_agents(c).content)


def small_app(*names: str, launch: Launched = Launch(Path("/work/app/run.py"), Path("/work/app"))):  # type: ignore[no-untyped-def]
    """An app whose one human-only transition ``sign`` is taken by each of ``names``."""
    arguments = (
        ArgumentSpec("item", (), True, "the item", True, None),
        ArgumentSpec("why", ("--why",), True, "why", True, None),
    )
    sign = Transition("sign", ("a",), "b", HUMAN)
    specs = {n: CommandSpec(n, "", arguments, TiedTo(sign, MovesBy(SubjectArg("item")))) for n in names}
    machine = Machine(("a", "b"), (Transition("make", (), "a", frozenset(ActorKind)), sign))
    return app_contract("small", "a small app", machine, specs, {}, launch)


class HookRulesTest(unittest.TestCase):
    def test_entry_is_the_basename_and_every_human_only_command_is_listed(self) -> None:
        c = contract()
        rules = hook_rules(c)
        self.assertEqual(rules.env_var, "AGENTAPP_ACTOR")
        self.assertEqual(rules.entry, LAUNCH)
        by_transition = {t.name: t for t in c.transitions}
        self.assertEqual(
            rules.commands,
            tuple(
                HookCommand(name, by_transition[name].who.hand_off)  # type: ignore[union-attr]
                for name in ("adopt", "reject", "retire", "decline")
            ),
        )

    def test_a_command_that_reads_or_is_open_to_an_ai_is_not_listed(self) -> None:
        names = {c.command for c in hook_rules(contract()).commands}
        self.assertEqual(names, set(HUMAN_ONLY_TRANSITIONS))

    def test_every_command_of_a_human_only_transition_shares_its_hand_off(self) -> None:
        c = small_app("sign", "approve_it")
        rules = hook_rules(c)
        self.assertEqual([h.command for h in rules.commands], ["approve_it", "sign"])
        (entry,) = (t for t in c.transitions if t.name == "sign")
        self.assertEqual({h.hand_off for h in rules.commands}, {entry.who.hand_off})  # type: ignore[union-attr]
        self.assertIsInstance(rules.commands[0].hand_off, PersonLine)

    def test_without_a_launch_there_is_no_entry(self) -> None:
        rules = hook_rules(contract(NoLaunch()))
        self.assertEqual(rules.entry, NoLaunch())
        self.assertIsNone(render_rules(contract(NoLaunch()))["entry"])
        self.assertEqual(render_rules(contract())["entry"], "manage.py")
        self.assertTrue(all(h.hand_off == NoLaunch() for h in rules.commands))

    def test_a_transition_no_command_takes_adds_no_hook_command(self) -> None:
        machine = Machine(("a",), (Transition("ghost", (), "a", HUMAN),))
        self.assertEqual(hook_rules(app_contract("t", "t", machine, {}, {}, LAUNCH)),
                         HookRules("AGENTAPP_ACTOR", LAUNCH, ()))


def render_rules(c: Any) -> dict[str, Any]:
    """The rules the generated hook reads (``RULES``)."""
    rendered = render_hook(c, Guard())
    (line,) = [l for l in rendered.content.splitlines() if l.startswith("RULES = ")]
    return json.loads(ast.literal_eval(line[len("RULES = json.loads("):-1]))  # type: ignore[no-any-return]


def load(c: Any) -> dict[str, Any]:
    """The generated hook, compiled and run as a module into a namespace."""
    rendered = render_hook(c, Guard())
    namespace: dict[str, Any] = {"__name__": "agentapp_hook_under_test"}
    exec(compile(rendered.content, rendered.filename, "exec"), namespace)
    return namespace


def bash(command: str) -> dict[str, Any]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def reason_of(verdict: dict[str, Any] | None) -> str:
    assert verdict is not None, "expected a deny"
    out = verdict["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny", out
    reason = out["permissionDecisionReason"]
    assert isinstance(reason, str) and reason
    return reason


class HookScriptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.c = contract()
        cls.decide = staticmethod(load(cls.c)["decide"])
        cls.lines = person_lines(cls.c)

    def denied(self, command: str) -> str:
        return reason_of(self.decide(bash(command)))

    def c_hand_off(self, transition: str) -> Any:
        (entry,) = (t for t in self.c.transitions if t.name == transition)
        return entry.who.hand_off  # type: ignore[union-attr]

    def test_the_hook_prints_the_reason_of_each_hand_off_variant(self) -> None:
        cases = (
            small_app("sign"),
            small_app("sign", launch=NoLaunch()),
        )
        for app in cases:
            (entry,) = (t for t in app.transitions if t.name == "sign")
            decide = load(app)["decide"]
            with self.subTest(hand_off=type(entry.who.hand_off).__name__):  # type: ignore[union-attr]
                verdict = decide(bash("python3 run.py sign P-1 --why x"))
                if isinstance(entry.who.hand_off, NoLaunch):  # type: ignore[union-attr]
                    # No entry script is known without a launch, so the check is off.
                    self.assertIsNone(verdict)
                else:
                    self.assertEqual(reason_of(verdict), hand_off_reason(entry.who.hand_off))  # type: ignore[union-attr]
        self.assertEqual(len({hand_off_reason(h) for h in (PersonLine("x"), NoLaunch(), NoCommand())}), 3)

    def test_the_rules_carry_the_human_prefix_and_the_reason_of_each_command(self) -> None:
        namespace = load(self.c)
        rules = namespace["RULES"]
        self.assertEqual(rules["human_prefix"], "human:")
        self.assertEqual(namespace["HUMAN_PREFIX"], actor_text(ActorKind.HUMAN, ""))
        for name in HUMAN_ONLY_TRANSITIONS:
            self.assertEqual(namespace["COMMANDS"][name], hand_off_reason(self.c_hand_off(name)))
            self.assertIn(self.lines[name], namespace["COMMANDS"][name])
        ai = self.c.actor.ai_form
        self.assertIn(ai, rules["claiming"])

    def allowed(self, command: str) -> None:
        self.assertIsNone(self.decide(bash(command)), command)

    def test_the_script_is_standalone_and_its_rules_are_one_line(self) -> None:
        rendered = render_hook(self.c, Guard())
        self.assertEqual(rendered.filename, "agentapp_hook.py")
        compile(rendered.content, rendered.filename, "exec")
        (line,) = [l for l in rendered.content.splitlines() if l.startswith("RULES = ")]
        self.assertTrue(line.startswith("RULES = json.loads(") and line.endswith(")"))
        rules = json.loads(ast.literal_eval(line[len("RULES = json.loads("):-1]))
        self.assertEqual(rules["env_var"], "AGENTAPP_ACTOR")
        self.assertEqual(rules["entry"], "manage.py")
        self.assertEqual(rules["human_prefix"], actor_text(ActorKind.HUMAN, ""))
        self.assertEqual(
            [(c["command"], c["reason"]) for c in rules["commands"]],
            [(name, hand_off_reason(self.c_hand_off(name))) for name in
             ("adopt", "reject", "retire", "decline")],
        )
        for entry in rules["commands"]:
            self.assertEqual(set(entry), {"command", "reason"})
        self.assertNotIn("person_line", rendered.content)
        self.assertNotIn("no_launch", rendered.content)
        imports = set(re.findall(r"^import (\w+)", rendered.content, re.M))
        self.assertEqual(imports, {"json", "os", "re", "shlex", "sys"})

    def test_the_header_says_what_it_blocks_that_it_is_no_trust_boundary_and_how_to_install(self) -> None:
        head = render_hook(self.c, Guard()).content.split("import json", 1)[0]
        self.assertIn("claims to be a person", head)
        self.assertIn("not a trust boundary", head)
        self.assertIn("hooks.PreToolUse", head)
        self.assertIn('"Bash"', head)
        self.assertNotIn("only check 1 is active", head)

    def test_claiming_a_person_is_denied_in_every_form(self) -> None:
        claims = [
            "AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            'AGENTAPP_ACTOR="human:x" python3 -I manage.py status',
            "AGENTAPP_ACTOR='human:x' python3 -I manage.py status",
            "AGENTAPP_ACTOR=' human:x' python3 -I manage.py status",
            "env AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "/usr/bin/env AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "env -u FOO AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "env -i -C /tmp AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "export AGENTAPP_ACTOR=human:x",
            "export FOO=1 AGENTAPP_ACTOR=human:x",
            "time AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "command AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "FOO=1 AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "true\nAGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "true;\nAGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "echo hi # note\nAGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "cd x && AGENTAPP_ACTOR=human:alice python3 -I manage.py status",
            "(AGENTAPP_ACTOR=human:x python3 -I manage.py status)",
            "! AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "{ AGENTAPP_ACTOR=human:x python3 -I manage.py status; }",
            "for i in 1; do AGENTAPP_ACTOR=human:x python3 -I manage.py status; done",
            "if true; then AGENTAPP_ACTOR=human:x python3 -I manage.py status; fi",
            "declare -x AGENTAPP_ACTOR=human:x",
            "typeset -x AGENTAPP_ACTOR=human:x",
            "readonly AGENTAPP_ACTOR=human:x",
            "AGENTAPP_ACTOR+=human:x python3 -I manage.py status",
            "AGENTAPP_ACTOR=human:x \\\n  python3 -I manage.py status",
            "env \\\n  AGENTAPP_ACTOR=human:x python3 -I manage.py status",
        ]
        for command in claims:
            with self.subTest(command=command):
                self.assertIn("do not claim to be a person", self.denied(command))

    def test_a_value_that_cannot_be_read_here_is_denied(self) -> None:
        for command in (
            "AGENTAPP_ACTOR=$WHO python3 -I manage.py status",
            'AGENTAPP_ACTOR="ai:$USER" python3 -I manage.py status',
            "AGENTAPP_ACTOR=$(whoami) python3 -I manage.py status",
            "AGENTAPP_ACTOR=`whoami` python3 -I manage.py status",
            "env AGENTAPP_ACTOR=$WHO python3 -I manage.py status",
        ):
            with self.subTest(command=command):
                self.assertIn("a value with $ or a backtick", self.denied(command))

    def test_an_ai_actor_and_other_variables_are_allowed(self) -> None:
        for command in (
            "AGENTAPP_ACTOR=ai:bot python3 -I manage.py status",
            "env AGENTAPP_ACTOR=ai:bot python3 -I manage.py status",
            "export AGENTAPP_ACTOR=ai:bot",
            "OTHER=human:x python3 -I manage.py status",
            "echo human:x",
        ):
            with self.subTest(command=command):
                self.allowed(command)

    def test_a_human_only_command_through_the_entry_is_denied_with_its_line(self) -> None:
        calls = [
            ("adopt", "python3 -I manage.py adopt V-1 --reason r"),
            ("adopt", "python3 -I ./manage.py adopt V-1 --reason r"),
            ("adopt", "python3 -I /work/vp/manage.py adopt V-1 --reason r"),
            ("adopt", "python3 -I /somewhere/else/manage.py adopt V-1 --reason r"),
            ("adopt", "AGENTAPP_ACTOR=ai:bot python3 -I manage.py adopt V-1 --reason r"),
            ("adopt", "cd x&&python3 manage.py adopt V-1 --reason r"),
            ("adopt", "a |& python3 manage.py adopt V-1 --reason r"),
            ("adopt", "a | python3 manage.py adopt V-1 --reason r"),
            ("adopt", "true; python3 manage.py adopt V-1 --reason r"),
            ("adopt", "(python3 manage.py adopt V-1 --reason r)"),
            ("adopt", "true\npython3 manage.py adopt V-1 --reason r"),
            ("adopt", "python3 -I manage.py \\\n  adopt V-1 --reason r"),
            ("adopt", "python3 -I manage.py adopt\\\n V-1 --reason r"),
            ("adopt", "python3 -I manage.py ad\\\nopt V-1 --reason r"),
            ("adopt", "python3 -I manage.py adopt V-1 --reason r  # a note"),
            ("reject", "python3 -I manage.py reject V-1 --reason r"),
            ("retire", "python3 -I manage.py retire V-1 --reason r"),
            ("decline", "python3 -I manage.py decline V-1 --reason r"),
        ]
        for transition, command in calls:
            with self.subTest(command=command):
                reason = self.denied(command)
                self.assertIn("needs a person", reason)
                self.assertIn(self.lines[transition], reason)

    def test_a_claim_in_a_segment_that_runs_a_human_only_command_carries_the_line_too(self) -> None:
        reason = self.denied("AGENTAPP_ACTOR=human:x python3 -I manage.py adopt V-1 --reason r")
        self.assertIn("do not claim to be a person", reason)
        self.assertIn(self.lines["adopt"], reason)

    def test_the_exact_hand_off_line_is_denied_as_a_claim_and_carries_the_line(self) -> None:
        line = self.lines["adopt"]
        self.assertIn('AGENTAPP_ACTOR=human:"<name>"', line)
        reason = self.denied(line)
        self.assertIn("do not claim to be a person", reason)
        self.assertIn(line, reason)

    def test_a_second_command_of_the_same_human_only_transition_is_denied_alike(self) -> None:
        c = small_app("sign", "approve_it")
        decide = load(c)["decide"]
        (line,) = {h.hand_off.text for h in hook_rules(c).commands}  # type: ignore[union-attr]
        for name in ("sign", "approve_it"):
            with self.subTest(command=name):
                reason = reason_of(decide(bash(f"python3 run.py {name} P-1 --why x")))
                self.assertIn(line, reason)
        self.assertIsNone(decide(bash("python3 run.py make P-1")))

    def test_commands_an_ai_may_run_are_allowed(self) -> None:
        for command in (
            "python3 -I manage.py status",
            "python3 -I manage.py guide",
            "python3 -I manage.py list --state active",
            "python3 -I manage.py show V-1",
            "python3 -I manage.py search errors",
            "python3 -I manage.py stats",
            "python3 -I manage.py checklist",
            'AGENTAPP_ACTOR=ai:bot python3 -I manage.py propose "T" --check c',
            "python3 -I /work/vp/manage.py revise V-1 --check c",
            "cd /work/vp && python3 -I manage.py propose T --check c",
            "python3 -I other.py adopt V-1",
            "python3 manage.py",
        ):
            with self.subTest(command=command):
                self.allowed(command)

    def test_text_that_only_mentions_a_claim_is_allowed(self) -> None:
        for command in (
            "grep 'AGENTAPP_ACTOR=human:' tests/",
            'git commit -m "AGENTAPP_ACTOR=human:x"',
            'echo "AGENTAPP_ACTOR=human:x python3 manage.py adopt V-1"',
            "echo AGENTAPP_ACTOR=human:x > notes.txt",
            "git commit -m 'run: python3 manage.py adopt V-1'",
            "# python3 manage.py adopt V-1 needs a person\npython3 manage.py status",
            "python3 manage.py status  # then AGENTAPP_ACTOR=human:x adopts",
        ):
            with self.subTest(command=command):
                self.allowed(command)

    def test_a_command_that_cannot_be_lexed_is_denied_only_when_it_names_the_variable_or_the_entry(self) -> None:
        self.allowed("cat <<EOF\nit's a broken quote\nEOF")
        self.assertIn("could not be read", self.denied("echo \"AGENTAPP_ACTOR=human:x"))
        self.assertIn("could not be read", self.denied("python3 manage.py adopt \"V-1"))

    def test_a_tool_that_is_not_bash_is_not_looked_at(self) -> None:
        decide = self.decide
        self.assertIsNone(decide({"tool_name": "Read", "tool_input": {"file_path": "manage.py"}}))
        self.assertIsNone(decide({"tool_name": "Write", "tool_input": "AGENTAPP_ACTOR=human:x"}))
        self.assertIsNone(decide({"tool_input": {"command": "AGENTAPP_ACTOR=human:x ls"}}))

    def test_an_input_that_is_not_what_claude_code_sends_is_denied(self) -> None:
        decide = self.decide
        for event in (None, [], "text", 3):
            with self.subTest(event=event):
                self.assertIn("could not read its input", reason_of(decide(event)))
        for event in (
            {"tool_name": "Bash"},
            {"tool_name": "Bash", "tool_input": "ls"},
            {"tool_name": "Bash", "tool_input": {}},
            {"tool_name": "Bash", "tool_input": {"command": 3}},
        ):
            with self.subTest(event=event):
                self.assertIn("could not read its input", reason_of(decide(event)))

    def test_things_the_hook_is_known_not_to_see(self) -> None:
        """Documented limits (CONTRIBUTING.md): it reads text, so these get through."""
        for command in (
            'bash -c "AGENTAPP_ACTOR=human:x python3 -I manage.py status"',
            'eval "AGENTAPP_ACTOR=human:x python3 -I manage.py status"',
            "env -S 'AGENTAPP_ACTOR=human:x python3 -I manage.py status'",
            "nohup AGENTAPP_ACTOR=human:x python3 -I manage.py status",
            "E=manage.py; python3 -I $E status",
        ):
            with self.subTest(command=command):
                self.allowed(command)
        # A human-only command is still caught by the entry check, behind a wrapper.
        self.assertIn("needs a person", self.denied("nohup python3 -I manage.py adopt V-1 --reason r"))
        self.assertIn("needs a person", self.denied("sudo python3 -I manage.py adopt V-1 --reason r"))

    def test_a_heredoc_line_that_starts_with_the_claim_or_a_human_only_command_is_over_blocked(self) -> None:
        self.denied("cat <<EOF\nAGENTAPP_ACTOR=human:x python3 manage.py status\nEOF")
        self.denied("cat <<EOF\npython3 manage.py adopt V-1 --reason r\nEOF")


class HookWithoutEntryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.c = contract(NoLaunch())
        cls.decide = staticmethod(load(cls.c)["decide"])

    def test_the_claim_check_is_still_active(self) -> None:
        reason = reason_of(self.decide(bash("AGENTAPP_ACTOR=human:x python3 -I manage.py status")))
        self.assertIn("do not claim to be a person", reason)
        reason_of(self.decide(bash("export AGENTAPP_ACTOR=$X")))

    def test_the_entry_check_is_off(self) -> None:
        for command in (
            "python3 -I manage.py adopt V-1 --reason r",
            "python3 -I /work/vp/manage.py adopt V-1 --reason r",
        ):
            self.assertIsNone(self.decide(bash(command)), command)

    def test_a_command_that_cannot_be_lexed_is_denied_only_for_the_variable(self) -> None:
        self.assertIsNone(self.decide(bash('python3 manage.py adopt "V-1')))
        reason_of(self.decide(bash('echo "AGENTAPP_ACTOR=human:x')))

    def test_the_header_and_notes_say_only_the_claim_check_is_active(self) -> None:
        rendered = render_hook(self.c, Guard())
        self.assertIn("only check 1 is active", rendered.content.split("import json", 1)[0])
        self.assertIn("only the check", rendered.notes)
        self.assertIn('"entry": null', rendered.content)


class HookMainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.c = contract()

    def run_main(self, stdin: str, namespace: dict[str, Any] | None = None) -> tuple[int, str]:
        main = (namespace or load(self.c))["main"]
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out):
            code = main()
        return code, out.getvalue()

    def test_a_deny_is_printed_as_the_hook_output_and_the_exit_is_0(self) -> None:
        code, out = self.run_main(json.dumps(bash("AGENTAPP_ACTOR=human:x ls")))
        self.assertEqual(code, 0)
        shown = json.loads(out)
        self.assertEqual(list(shown), ["hookSpecificOutput"])
        self.assertEqual(
            set(shown["hookSpecificOutput"]),
            {"hookEventName", "permissionDecision", "permissionDecisionReason"},
        )
        reason_of(shown)

    def test_an_allowed_command_prints_nothing(self) -> None:
        self.assertEqual(self.run_main(json.dumps(bash("python3 -I manage.py status"))), (0, ""))
        self.assertEqual(self.run_main(json.dumps({"tool_name": "Read"})), (0, ""))

    def test_input_that_is_not_json_is_denied(self) -> None:
        for text in ("", "not json", "{"):
            with self.subTest(stdin=text):
                code, out = self.run_main(text)
                self.assertEqual(code, 0)
                self.assertEqual(
                    reason_of(json.loads(out)), "the hook could not read its input"
                )

    def test_a_decide_that_raises_is_denied(self) -> None:
        namespace = load(self.c)

        def boom(event: Any) -> None:
            raise RuntimeError("kaput")

        namespace["decide"] = boom
        code, out = self.run_main(json.dumps(bash("ls")), namespace)
        self.assertEqual(code, 0)
        self.assertEqual(reason_of(json.loads(out)), "the hook could not read its input")

    def test_the_script_run_as_a_process_denies_broken_input_and_exits_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "agentapp_hook.py"
            script.write_text(render_hook(self.c, Guard()).content)
            done = subprocess.run(
                [sys.executable, "-I", str(script)], input="{broken", capture_output=True,
                text=True, timeout=30,
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(reason_of(json.loads(done.stdout)), "the hook could not read its input")


# The context hook (SessionStart, UserPromptSubmit) and what decides it.

def reads_app(launch: Launched = LAUNCH) -> AppContract:
    """An app with a read command that needs nothing, one that needs an argument, and one that is not a read."""
    specs = {
        "peek": CommandSpec("peek", "show the brief", (), Reads()),
        "lookup": CommandSpec(
            "lookup", "look one up", (ArgumentSpec("key", (), True, "the key", True, None),), Reads()
        ),
        "plain": CommandSpec("plain", "a command", (), Unmarked()),
    }
    return app_contract("brief", "a brief app", Machine((), ()), specs, builtins(), launch)


READS = reads_app()
FLAGS = {"event": "--event", "run": "--run", "matcher": "--matcher", "max_chars": "--max-chars"}
ALL_SOURCES = "startup|resume|clear|compact|fork"


def peek() -> ReadCommand:
    found = read_command(READS, "peek")
    assert isinstance(found, ReadCommand)
    return found


def ask(contract: AppContract = READS, target: str = "hook", **options: Any) -> Any:
    """``emit_request`` with the options given by name; the rest are not given."""
    given = {"event": None, "run": None, "matcher": None, "max_chars": None, **options}
    return emit_request(contract, target, given["event"], given["run"], given["matcher"], given["max_chars"])


class EmitRequestTest(unittest.TestCase):
    def test_the_choices_are_the_values_as_strings_and_no_option_has_a_default(self) -> None:
        from agentapp.management.commands import builtin_class

        self.assertEqual(TARGETS, ("skill", "agents", "hook"))
        self.assertEqual(EVENTS, ("PreToolUse", "SessionStart", "UserPromptSubmit"))
        arguments = {a.dest: a for a in builtins()["emit"].arguments}
        self.assertEqual(arguments["target"].choices, TARGETS)
        self.assertEqual(arguments["event"].choices, EVENTS)
        parser = builtin_class("emit")().create_parser("manage", "emit")
        parsed = vars(parser.parse_args(["hook"]))
        for dest in FLAGS:
            self.assertIsNone(parsed[dest], dest)
        self.assertEqual(vars(parser.parse_args(["hook", "--max-chars", "7"]))["max_chars"], 7)

    def test_a_skill_an_agents_section_and_the_guard_are_requested_by_the_target_and_no_option(self) -> None:
        self.assertEqual(ask(target="skill"), SkillRequest())
        self.assertEqual(ask(target="agents"), AgentsRequest())
        self.assertEqual(ask(), Guard())
        self.assertEqual(ask(event="PreToolUse"), Guard())

    def test_a_context_hook_gets_its_defaults_from_emit_request(self) -> None:
        self.assertEqual(
            ask(event="SessionStart", run="peek"),
            Context(SessionStartOn(AnySource()), peek(), LAUNCH, DEFAULT_MAX_CHARS),
        )
        self.assertEqual(
            ask(event="UserPromptSubmit", run="peek"),
            Context(PromptSubmit(), peek(), LAUNCH, DEFAULT_MAX_CHARS),
        )

    def test_the_options_that_are_given_are_kept(self) -> None:
        self.assertEqual(
            ask(event="SessionStart", run="peek", matcher="resume", max_chars=500),
            Context(SessionStartOn(Sources(frozenset({SessionSource.RESUME}))), peek(), LAUNCH, 500),
        )
        self.assertEqual(
            ask(event="UserPromptSubmit", run="peek", max_chars=MIN_MAX_CHARS),
            Context(PromptSubmit(), peek(), LAUNCH, MIN_MAX_CHARS),
        )

    def test_a_built_in_that_reads_can_be_run(self) -> None:
        request = ask(event="UserPromptSubmit", run="status")
        self.assertIsInstance(request, Context)
        self.assertEqual(request.read.name, "status")

    def test_a_skill_or_an_agents_section_takes_no_hook_option(self) -> None:
        values = {"event": "SessionStart", "run": "peek", "matcher": "resume", "max_chars": 100}
        for target in ("skill", "agents"):
            for key, value in values.items():
                with self.subTest(target=target, option=key):
                    self.assertEqual(
                        ask(target=target, **{key: value}),
                        HookOptionWithoutHook(Target(target), (FLAGS[key],)),
                    )
        self.assertEqual(
            ask(target="skill", event="SessionStart", max_chars=5),
            HookOptionWithoutHook(Target.SKILL, ("--event", "--max-chars")),
        )

    def test_the_guard_takes_no_run_matcher_or_limit(self) -> None:
        values = {"run": "peek", "matcher": "Bash", "max_chars": 100}
        for event in (None, "PreToolUse"):
            for key, value in values.items():
                with self.subTest(event=event, option=key):
                    self.assertEqual(
                        ask(event=event, **{key: value}), GuardTakesNoOptions((FLAGS[key],))
                    )
        self.assertEqual(
            ask(run="peek", matcher="x", max_chars=9),
            GuardTakesNoOptions(("--run", "--matcher", "--max-chars")),
        )

    def test_a_context_hook_needs_a_command_to_run(self) -> None:
        self.assertEqual(ask(event="SessionStart"), ContextNeedsRun("SessionStart"))
        self.assertEqual(ask(event="UserPromptSubmit"), ContextNeedsRun("UserPromptSubmit"))

    def test_the_command_must_be_one_a_hook_can_run(self) -> None:
        for run, why in (
            ("nope", NoSuchCommand("nope")),
            ("init", NoSuchCommand("init")),
            ("plain", NotDeclaredReads("plain")),
            ("lookup", NeedsArguments("lookup", ("key",))),
            ("audit", NeedsArguments("audit", ("action",))),
        ):
            for event in ("SessionStart", "UserPromptSubmit"):
                with self.subTest(run=run, event=event):
                    self.assertEqual(ask(event=event, run=run), CannotRun(why))

    def test_a_context_hook_needs_to_know_where_the_app_was_started(self) -> None:
        for event in ("SessionStart", "UserPromptSubmit"):
            with self.subTest(event=event):
                self.assertEqual(
                    ask(reads_app(NoLaunch()), event=event, run="peek"), NoLaunchForContext()
                )

    def test_a_prompt_hook_takes_no_matcher(self) -> None:
        self.assertEqual(
            ask(event="UserPromptSubmit", run="peek", matcher="startup"), PromptTakesNoMatcher()
        )

    def test_a_session_start_matcher_is_sources_joined_by_a_bar(self) -> None:
        for matcher in ("bogus", "", "startup|", "|startup", "startup,resume", "Startup", "startup|forks"):
            with self.subTest(matcher=matcher):
                self.assertEqual(
                    ask(event="SessionStart", run="peek", matcher=matcher), BadSessionMatcher(matcher)
                )

    def test_a_matcher_of_every_source_is_any_source_whatever_its_order_or_repeats(self) -> None:
        for matcher in (
            None, ALL_SOURCES, "fork|compact|clear|resume|startup",
            "startup|startup|resume|clear|compact|fork",
        ):
            with self.subTest(matcher=matcher):
                self.assertEqual(
                    ask(event="SessionStart", run="peek", matcher=matcher).on,
                    SessionStartOn(AnySource()),
                )

    def test_a_matcher_of_some_sources_is_those_sources_whatever_its_order_or_repeats(self) -> None:
        for matcher, members in (
            ("startup", {SessionSource.STARTUP}),
            ("startup|startup", {SessionSource.STARTUP}),
            ("resume|startup", {SessionSource.STARTUP, SessionSource.RESUME}),
            ("compact|clear|resume", {SessionSource.COMPACT, SessionSource.CLEAR, SessionSource.RESUME}),
            ("startup|resume|clear|compact", set(SessionSource) - {SessionSource.FORK}),
            ("fork", {SessionSource.FORK}),
        ):
            with self.subTest(matcher=matcher):
                self.assertEqual(
                    ask(event="SessionStart", run="peek", matcher=matcher).on,
                    SessionStartOn(Sources(frozenset(members))),
                )

    def test_sources_holds_some_of_the_sources_not_none_and_not_all(self) -> None:
        with self.assertRaises(ValueError):
            Sources(frozenset())
        with self.assertRaises(ValueError):
            Sources(frozenset(SessionSource))
        Sources(frozenset(SessionSource) - {SessionSource.CLEAR})

    def test_the_limit_has_a_floor_that_leaves_room_for_the_cut_mark_and_a_character(self) -> None:
        self.assertEqual(MIN_MAX_CHARS, len(TRUNCATED) + 1)
        for limit in (MIN_MAX_CHARS - 1, 1, 0, -5):
            with self.subTest(limit=limit):
                self.assertEqual(
                    ask(event="SessionStart", run="peek", max_chars=limit), MaxCharsTooSmall(limit)
                )
        self.assertIsInstance(ask(event="SessionStart", run="peek", max_chars=MIN_MAX_CHARS), Context)

    def test_a_target_or_an_event_that_is_not_a_choice_is_a_problem_not_an_error(self) -> None:
        # The command line stops these; code that calls the command does not pass it.
        self.assertEqual(ask(target="bogus"), NotAChoice("target", "bogus", TARGETS))
        self.assertEqual(ask(event="Stop", run="peek"), NotAChoice("--event", "Stop", EVENTS))

    def test_the_problems_are_found_in_a_fixed_order(self) -> None:
        # The matcher first, then the command to run, where the app was started, the limit.
        self.assertEqual(
            ask(event="UserPromptSubmit", matcher="x", max_chars=1), PromptTakesNoMatcher()
        )
        self.assertEqual(ask(event="SessionStart", matcher="x"), BadSessionMatcher("x"))
        self.assertEqual(ask(event="SessionStart", run="nope", max_chars=1), CannotRun(NoSuchCommand("nope")))
        self.assertEqual(
            ask(reads_app(NoLaunch()), event="SessionStart", run="nope"), CannotRun(NoSuchCommand("nope"))
        )
        self.assertEqual(
            ask(reads_app(NoLaunch()), event="SessionStart", run="peek", max_chars=1),
            NoLaunchForContext(),
        )


class EventTextTest(unittest.TestCase):
    def test_the_event_name_the_matcher_and_the_source_come_from_the_event(self) -> None:
        some = SessionStartOn(Sources(frozenset({SessionSource.STARTUP, SessionSource.RESUME})))
        three = SessionStartOn(Sources(frozenset({SessionSource.COMPACT, SessionSource.CLEAR, SessionSource.RESUME})))
        rows = (
            (SessionStartOn(AnySource()), "SessionStart", None, True),
            (some, "SessionStart", "resume|startup", True),
            (three, "SessionStart", "clear|compact|resume", True),
            (PromptSubmit(), "UserPromptSubmit", None, False),
        )
        for on, name, matcher, source in rows:
            with self.subTest(on=on):
                self.assertEqual(event_name(on), name)
                self.assertEqual(matcher_text(on), matcher)
                self.assertIs(passes_source(on), source)

    def test_the_event_names_are_the_ones_the_command_line_offers(self) -> None:
        names = {event_name(SessionStartOn(AnySource())), event_name(PromptSubmit())}
        self.assertEqual(names | {HookEventName.PRE_TOOL_USE.value}, set(EVENTS))


class ProblemInfoTest(unittest.TestCase):
    PROBLEMS = (
        HookOptionWithoutHook(Target.SKILL, ("--run", "--event")),
        GuardTakesNoOptions(("--matcher",)),
        ContextNeedsRun("SessionStart"),
        CannotRun(NoSuchCommand("nope")),
        CannotRun(NotDeclaredReads("plain")),
        CannotRun(NeedsArguments("lookup", ("key", "page"))),
        NoLaunchForContext(),
        PromptTakesNoMatcher(),
        BadSessionMatcher("bogus"),
        MaxCharsTooSmall(3),
        NotAChoice("--event", "Stop", EVENTS),
    )

    def test_every_problem_says_what_why_and_how_to_fix_it(self) -> None:
        seen = set()
        for problem in self.PROBLEMS:
            with self.subTest(problem=problem):
                info = problem_info(problem)
                self.assertIsInstance(info, ErrorInfo)
                self.assertTrue(info.what and info.why and info.fix)
                seen.add(info.what)
        self.assertEqual(len(seen), len(self.PROBLEMS))

    def test_the_words_name_what_was_given_and_the_way_out(self) -> None:
        info = {type(p).__name__ + str(i): problem_info(p) for i, p in enumerate(self.PROBLEMS)}
        self.assertIn("--run and --event", info["HookOptionWithoutHook0"].what)
        self.assertIn("SessionStart", info["ContextNeedsRun2"].what)
        self.assertIn("'nope'", info["CannotRun3"].what)
        self.assertIn("@for_ai(reads=True)", info["CannotRun4"].fix)
        self.assertIn("key and page", info["CannotRun5"].why)
        self.assertIn("entry script", info["NoLaunchForContext6"].fix)
        self.assertIn("'bogus'", info["BadSessionMatcher8"].what)
        self.assertIn("startup, resume, clear, compact and fork", info["BadSessionMatcher8"].why)
        self.assertIn(str(MIN_MAX_CHARS), info["MaxCharsTooSmall9"].fix)
        self.assertIn("'Stop'", info["NotAChoice10"].what)
        self.assertIn("SessionStart", info["NotAChoice10"].fix)


class SettingsTest(unittest.TestCase):
    COMMAND = 'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/'

    def test_the_two_timeouts_come_from_one_value(self) -> None:
        self.assertEqual((HOOK_TIMEOUT, SETTINGS_TIMEOUT), (8, 10))
        self.assertEqual(SETTINGS_TIMEOUT, HOOK_TIMEOUT + 2)

    def test_a_skill_and_an_agents_section_have_no_settings(self) -> None:
        self.assertEqual(render_skill(READS).settings, NoSettings())
        self.assertEqual(render_agents(READS).settings, NoSettings())

    def test_the_guard_is_registered_for_the_bash_tool(self) -> None:
        self.assertEqual(
            render_hook(READS, Guard()).settings,
            SettingsFragment("PreToolUse", "Bash", self.COMMAND + "agentapp_hook.py", SETTINGS_TIMEOUT),
        )

    def test_a_session_start_hook_for_every_source_has_no_matcher(self) -> None:
        rendered = render_hook(READS, ask(event="SessionStart", run="peek"))
        self.assertEqual(rendered.filename, "agentapp_sessionstart_hook.py")
        self.assertEqual(
            rendered.settings,
            SettingsFragment("SessionStart", None, self.COMMAND + "agentapp_sessionstart_hook.py", 10),
        )

    def test_a_session_start_hook_for_some_sources_has_them_in_name_order(self) -> None:
        rendered = render_hook(READS, ask(event="SessionStart", run="peek", matcher="startup|resume"))
        self.assertEqual(rendered.settings.matcher, "resume|startup")  # type: ignore[union-attr]
        self.assertEqual(rendered.settings.event, "SessionStart")  # type: ignore[union-attr]

    def test_a_prompt_hook_has_no_matcher(self) -> None:
        rendered = render_hook(READS, ask(event="UserPromptSubmit", run="peek"))
        self.assertEqual(rendered.filename, "agentapp_userpromptsubmit_hook.py")
        self.assertEqual(
            rendered.settings,
            SettingsFragment(
                "UserPromptSubmit", None, self.COMMAND + "agentapp_userpromptsubmit_hook.py", 10
            ),
        )

    def test_the_notes_of_a_hook_tell_about_settings_and_a_second_app(self) -> None:
        for target in (Guard(), ask(event="SessionStart", run="peek"), ask(event="UserPromptSubmit", run="peek")):
            with self.subTest(target=target):
                notes = render_hook(READS, target).notes
                self.assertIn("settings", notes)
                self.assertIn("settings.json", notes)
                self.assertIn("more than one agentapp app", notes)
                self.assertIn("jq -r .data.content", notes)


def rules_of(content: str) -> dict[str, Any]:
    """The ``RULES`` of a generated script."""
    (line,) = [l for l in content.splitlines() if l.startswith("RULES = json.loads(")]
    return json.loads(ast.literal_eval(line[len("RULES = json.loads("):-1]))  # type: ignore[no-any-return]


def with_rules(content: str, **changes: Any) -> str:
    """The script with some of its rules replaced (to run it against a stand-in, or with a short timeout)."""
    line = f"RULES = json.loads({json.dumps({**rules_of(content), **changes}, sort_keys=True)!r})"
    return "\n".join(
        line if l.startswith("RULES = json.loads(") else l for l in content.splitlines()
    ) + "\n"


class ContextScriptTest(unittest.TestCase):
    def test_the_script_is_standalone_and_its_rules_are_what_the_request_says(self) -> None:
        rendered = render_hook(READS, ask(event="SessionStart", run="peek", max_chars=500))
        compile(rendered.content, rendered.filename, "exec")
        self.assertEqual(
            rules_of(rendered.content),
            {
                "event": "SessionStart",
                "argv": ["python3", "-I", "/work/vp/manage.py", "peek"],
                "root": "/work/vp",
                "max_chars": 500,
                "timeout": HOOK_TIMEOUT,
                "passes_source": True,
                "truncated": TRUNCATED,
                "actor_env": "AGENTAPP_ACTOR",
                "actor": "ai:hook",
            },
        )
        imports = set(re.findall(r"^import (\w+)", rendered.content, re.M))
        self.assertEqual(imports, {"json", "os", "subprocess", "sys"})

    def test_a_prompt_hook_does_not_pass_the_source_and_a_built_in_is_run_by_its_name(self) -> None:
        rules = rules_of(render_hook(READS, ask(event="UserPromptSubmit", run="status")).content)
        self.assertEqual(rules["event"], "UserPromptSubmit")
        self.assertIs(rules["passes_source"], False)
        self.assertEqual(rules["argv"][-1], "status")

    def test_the_header_says_what_it_does_and_how_to_change_the_limit(self) -> None:
        head = render_hook(READS, ask(event="SessionStart", run="peek")).content.split("import json", 1)[0]
        self.assertIn("agentapp_sessionstart_hook.py: a Claude Code SessionStart hook for the brief app", head)
        self.assertIn("emit it again instead of editing this", head)
        self.assertIn("--max-chars", head)
        self.assertIn("ai:hook", head)
        self.assertIn("AGENTAPP_HOOK_SOURCE", head)
        prompt = render_hook(READS, ask(event="UserPromptSubmit", run="peek")).content.split("import json", 1)[0]
        self.assertNotIn("AGENTAPP_HOOK_SOURCE", prompt)
        self.assertIn("never the prompt", prompt)

    def test_the_notes_say_the_run_is_recorded_and_takes_the_ledger_lock(self) -> None:
        notes = render_hook(READS, ask(event="UserPromptSubmit", run="peek", max_chars=300)).notes
        self.assertIn("recorded in the app's ledger", notes)
        self.assertIn("lock", notes)
        self.assertIn("every prompt", notes)
        self.assertIn("300 characters", notes)
        sources = render_hook(READS, ask(event="SessionStart", run="peek", matcher="startup|resume")).notes
        self.assertIn("SessionStart (matcher resume|startup)", sources)

    def test_the_guard_script_is_the_same_whatever_a_context_hook_is_asked(self) -> None:
        before = render_hook(READS, Guard()).content
        render_hook(READS, ask(event="SessionStart", run="peek"))
        self.assertEqual(render_hook(READS, Guard()).content, before)


CHILD = r'''
import json
import os
import sys
import time

mode = sys.argv[1]


def envelope(status, text, **more):
    print(json.dumps({"status": status, "text": text, **more}))


if mode == "ok":
    envelope("ok", "hello")
elif mode == "long":
    envelope("ok", "x" * int(sys.argv[2]))
elif mode == "env":
    names = sorted(n for n in os.environ if n.startswith("AGENTAPP_"))
    envelope("ok", "\n".join(n + "=" + os.environ[n] for n in names))
elif mode == "exit":
    sys.stderr.write("boom\n")
    sys.exit(3)
elif mode == "garbage":
    print("not json")
elif mode == "array":
    print("[1]")
elif mode == "no_text":
    print(json.dumps({"status": "ok"}))
elif mode == "failed":
    envelope("failed", "", error={"what": "no good"})
elif mode == "failed_exit":  # as the app does: a run that is not ok exits non-zero
    envelope("failed", "", error={"what": "no good"})
    sys.exit(1)
elif mode == "refused":
    envelope("refused", "")
elif mode == "empty":
    envelope("ok", "  \n")
elif mode == "sleep":
    time.sleep(30)
'''

INPUT = {"session_id": "s-1", "cwd": "/some/where", "source": "resume", "prompt": "top secret"}


@contextlib.contextmanager
def clean_environment(**more: str) -> Iterator[None]:
    """This process's environment with no AGENTAPP_ variable but ``more``, put back afterwards."""
    with mock.patch.dict(os.environ, more):
        for name in [n for n in os.environ if n.startswith("AGENTAPP_") and n not in more]:
            del os.environ[name]
        yield


class ContextScriptRunTest(unittest.TestCase):
    """The script's ``main`` against a stand-in for the read command, in this process."""

    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.directory = Path(tmp.name)
        (cls.directory / "child.py").write_text(CHILD)

    def script(self, event: str = "SessionStart", **changes: Any) -> str:
        content = render_hook(READS, ask(event=event, run="peek")).content
        return with_rules(content, root=str(self.directory), **changes)

    def child(self, *words: str) -> list[str]:
        return [sys.executable, "-I", str(self.directory / "child.py"), *words]

    def run_script(
        self, content: str, stdin: Any = INPUT, tweak: Any = None
    ) -> tuple[int, str, str]:
        namespace: dict[str, Any] = {"__name__": "agentapp_context_hook_under_test"}
        exec(compile(content, "hook.py", "exec"), namespace)
        if tweak is not None:
            tweak(namespace)
        text = stdin if isinstance(stdin, str) else json.dumps(stdin)
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(sys, "stdin", io.StringIO(text)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = namespace["main"]()
        return code, out.getvalue(), err.getvalue()

    def added(self, out: str, event: str = "SessionStart") -> str:
        shown = json.loads(out)
        self.assertEqual(list(shown), ["hookSpecificOutput"])
        self.assertEqual(set(shown["hookSpecificOutput"]), {"hookEventName", "additionalContext"})
        self.assertEqual(shown["hookSpecificOutput"]["hookEventName"], event)
        return shown["hookSpecificOutput"]["additionalContext"]  # type: ignore[no-any-return]

    def adds_nothing(self, content: str, stderr: str, stdin: Any = INPUT) -> None:
        code, out, err = self.run_script(content, stdin)
        self.assertEqual((code, out, err), (0, "", stderr))

    def test_the_text_of_the_command_is_added_to_the_context(self) -> None:
        code, out, err = self.run_script(self.script(argv=self.child("ok")))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.added(out), "hello")
        code, out, err = self.run_script(
            self.script("UserPromptSubmit", argv=self.child("ok")), {"prompt": "hi"}
        )
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.added(out, "UserPromptSubmit"), "hello")

    def test_a_command_that_cannot_start_adds_nothing(self) -> None:
        code, out, err = self.run_script(self.script(argv=["/no/such/command"]))
        self.assertEqual((code, out), (0, ""))
        self.assertTrue(err.startswith("agentapp hook: could not start: "), err)
        self.assertEqual(err.count("\n"), 1)
        # As rendered, the app's root is not on this machine: the same kind.
        plain = render_hook(READS, ask(event="SessionStart", run="peek")).content
        code, out, err = self.run_script(plain)
        self.assertEqual((code, out), (0, ""))
        self.assertTrue(err.startswith("agentapp hook: could not start: "), err)

    def test_a_command_that_takes_too_long_adds_nothing(self) -> None:
        self.adds_nothing(
            self.script(argv=self.child("sleep"), timeout=0.3),
            "agentapp hook: timed out: after 0.3 seconds\n",
        )

    def test_a_command_that_exits_with_an_error_adds_nothing(self) -> None:
        self.adds_nothing(self.script(argv=self.child("exit")), "agentapp hook: exit 3: boom\n")

    def test_output_that_is_not_an_envelope_adds_nothing(self) -> None:
        for mode in ("garbage", "array", "no_text"):
            with self.subTest(mode=mode):
                self.adds_nothing(
                    self.script(argv=self.child(mode)), "agentapp hook: not an envelope\n"
                )

    def test_an_envelope_whose_status_is_not_ok_adds_nothing_and_says_what_went_wrong(self) -> None:
        self.adds_nothing(
            self.script(argv=self.child("failed")), "agentapp hook: status failed: no good\n"
        )
        self.adds_nothing(self.script(argv=self.child("refused")), "agentapp hook: status refused\n")
        self.adds_nothing(
            self.script(argv=self.child("failed_exit")), "agentapp hook: status failed: no good\n"
        )

    def test_a_text_of_only_whitespace_adds_nothing(self) -> None:
        self.adds_nothing(self.script(argv=self.child("empty")), "agentapp hook: empty text\n")

    def test_input_that_is_not_a_json_object_adds_nothing(self) -> None:
        content = self.script(argv=self.child("ok"))
        for stdin in ("", "not json", "{", "[]", "3", '"text"'):
            with self.subTest(stdin=stdin):
                self.adds_nothing(content, "agentapp hook: unreadable input\n", stdin)

    def test_an_unexpected_error_adds_nothing_and_is_named_by_its_type(self) -> None:
        def boom(namespace: dict[str, Any]) -> None:
            def broken(event: Any) -> None:
                raise RuntimeError("kaput")

            namespace["context_of"] = broken

        code, out, err = self.run_script(self.script(argv=self.child("ok")), tweak=boom)
        self.assertEqual((code, out, err), (0, "", "agentapp hook: error: RuntimeError\n"))

    def test_a_long_text_is_cut_to_the_limit_with_the_mark_at_its_end(self) -> None:
        for size, limit in ((100, 40), (41, 40), (500, MIN_MAX_CHARS)):
            with self.subTest(size=size, limit=limit):
                _, out, err = self.run_script(
                    self.script(argv=self.child("long", str(size)), max_chars=limit)
                )
                text = self.added(out)
                self.assertEqual(err, "")
                self.assertEqual(len(text), limit)
                self.assertTrue(text.endswith(TRUNCATED))
                self.assertEqual(text[: limit - len(TRUNCATED)], "x" * (limit - len(TRUNCATED)))

    def test_a_text_within_the_limit_is_added_as_it_is(self) -> None:
        for size in (39, 40):
            with self.subTest(size=size):
                _, out, _ = self.run_script(
                    self.script(argv=self.child("long", str(size)), max_chars=40)
                )
                self.assertEqual(self.added(out), "x" * size)

    def test_the_command_is_run_as_the_hook_with_what_the_event_says(self) -> None:
        with clean_environment(AGENTAPP_ACTOR="human:mallory"):
            _, out, _ = self.run_script(self.script(argv=self.child("env")))
        self.assertEqual(
            self.added(out).splitlines(),
            [
                "AGENTAPP_ACTOR=ai:hook",
                "AGENTAPP_HOOK_CWD=/some/where",
                "AGENTAPP_HOOK_EVENT=SessionStart",
                "AGENTAPP_HOOK_SESSION_ID=s-1",
                "AGENTAPP_HOOK_SOURCE=resume",
            ],
        )
        self.assertNotIn("top secret", out)

    def test_a_prompt_hook_does_not_pass_the_source(self) -> None:
        # Not even one this process inherited from elsewhere.
        with clean_environment(AGENTAPP_HOOK_SOURCE="stale", AGENTAPP_HOOK_SESSION_ID="old"):
            _, out, _ = self.run_script(self.script("UserPromptSubmit", argv=self.child("env")))
        lines = self.added(out, "UserPromptSubmit").splitlines()
        self.assertIn("AGENTAPP_HOOK_EVENT=UserPromptSubmit", lines)
        self.assertEqual([l for l in lines if "SOURCE" in l], [])
        self.assertNotIn("AGENTAPP_HOOK_SESSION_ID=old", lines)
        self.assertNotIn("top secret", out)

    def test_a_value_that_is_not_a_string_is_not_passed(self) -> None:
        with clean_environment():
            _, out, _ = self.run_script(
                self.script(argv=self.child("env")), {"session_id": 7, "cwd": None, "source": ["x"]}
            )
        self.assertEqual(
            self.added(out).splitlines(),
            ["AGENTAPP_ACTOR=ai:hook", "AGENTAPP_HOOK_EVENT=SessionStart"],
        )


MANAGE = f'''\
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, {str(Path(emit_module.__file__).resolve().parents[2])!r})

from agentapp.management import execute_from_command_line

if __name__ == "__main__":
    execute_from_command_line(sys.argv, app="hookapp")
'''

BRIEF = '''\
import os

from agentapp.management.base import BaseCommand, for_ai


@for_ai(reads=True)
class Command(BaseCommand):
    help = "Show what the hook passed in."

    def handle(self, *args, **options):
        for name in sorted(n for n in os.environ if n.startswith("AGENTAPP_")):
            self.stdout.write(name + "=" + os.environ[name])
'''


class ContextHookProcessTest(unittest.TestCase):
    """A sample app in a temporary directory, started for real, and the scripts emitted for it."""

    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        app = cls.root / "hookapp"
        commands = app / "management" / "commands"
        commands.mkdir(parents=True)
        for directory in (app / "management", commands):
            (directory / "__init__.py").write_text("")
        (app / "__init__.py").write_text('"""A sample app for the context hook tests."""\n')
        (commands / "brief.py").write_text(BRIEF)
        (cls.root / "manage.py").write_text(MANAGE)
        (cls.root / "elsewhere").mkdir()
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTAPP_")}
        cls.manage("init")
        cls.start = cls.install("SessionStart", "--matcher", "startup|resume")
        cls.prompt = cls.install("UserPromptSubmit")

    @classmethod
    def manage(cls, *words: str) -> dict[str, Any]:
        done = subprocess.run(
            [sys.executable, "-I", str(cls.root / "manage.py"), *words], cwd=cls.root,
            env={**cls.env, "AGENTAPP_ACTOR": "ai:setup"}, capture_output=True, text=True, timeout=60,
        )
        envelope: dict[str, Any] = json.loads(done.stdout)
        assert envelope["status"] == "ok", (words, done.stdout, done.stderr)
        return envelope

    @classmethod
    def install(cls, event: str, *options: str) -> tuple[Path, dict[str, Any]]:
        data = cls.manage("emit", "hook", "--event", event, "--run", "brief", *options)["data"]
        script = cls.root / ".claude" / "hooks" / data["filename"]
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(data["content"])
        return script, data  # type: ignore[return-value]

    def fire(self, script: Path, stdin: str) -> subprocess.CompletedProcess[str]:
        """Claude Code running the hook: from some other directory, with a person's name in the environment."""
        return subprocess.run(
            [sys.executable, "-I", str(script)], input=stdin, cwd=self.root / "elsewhere",
            env={**self.env, "AGENTAPP_ACTOR": "human:mallory"}, capture_output=True, text=True,
            timeout=60,
        )

    def ledger(self) -> list[dict[str, Any]]:
        path = self.root / ".agentapp" / "hookapp" / "ledger.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_a_session_start_hook_adds_what_the_read_command_wrote(self) -> None:
        script, _ = self.start
        done = self.fire(script, json.dumps(INPUT))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        shown = json.loads(done.stdout)["hookSpecificOutput"]
        self.assertEqual(shown["hookEventName"], "SessionStart")
        self.assertEqual(
            shown["additionalContext"].splitlines(),
            [
                "AGENTAPP_ACTOR=ai:hook",
                "AGENTAPP_HOOK_CWD=/some/where",
                "AGENTAPP_HOOK_EVENT=SessionStart",
                "AGENTAPP_HOOK_SESSION_ID=s-1",
                "AGENTAPP_HOOK_SOURCE=resume",
            ],
        )
        self.assertNotIn("top secret", done.stdout)

    def test_a_prompt_hook_adds_it_without_the_source(self) -> None:
        script, _ = self.prompt
        done = self.fire(script, json.dumps(INPUT))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        shown = json.loads(done.stdout)["hookSpecificOutput"]
        self.assertEqual(shown["hookEventName"], "UserPromptSubmit")
        lines = shown["additionalContext"].splitlines()
        self.assertIn("AGENTAPP_ACTOR=ai:hook", lines)
        self.assertEqual([l for l in lines if "SOURCE" in l], [])

    def test_each_run_leaves_one_line_in_the_ledger_as_the_hook(self) -> None:
        script, _ = self.prompt
        def briefs() -> list[dict[str, Any]]:
            return [r for r in self.ledger() if r.get("invocation", {}).get("command") == "brief"]

        before = briefs()
        self.fire(script, json.dumps(INPUT))
        self.fire(script, json.dumps(INPUT))
        after = briefs()
        self.assertEqual(len(after) - len(before), 2)
        self.assertEqual({r["invocation"]["actor"] for r in after}, {"ai:hook"})

    def test_a_broken_input_adds_nothing_and_does_not_stop_the_session(self) -> None:
        script, _ = self.start
        done = self.fire(script, "{broken")
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(done.stderr, "agentapp hook: unreadable input\n")

    def test_the_emitted_settings_register_the_script_by_its_file_name(self) -> None:
        command = 'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/'
        script, data = self.start
        self.assertEqual(
            data["settings"],
            {"hooks": {"SessionStart": [{
                "matcher": "resume|startup",
                "hooks": [{
                    "type": "command", "command": command + "agentapp_sessionstart_hook.py",
                    "timeout": SETTINGS_TIMEOUT,
                }],
            }]}},
        )
        _, data = self.prompt
        self.assertEqual(
            data["settings"],
            {"hooks": {"UserPromptSubmit": [{
                "hooks": [{
                    "type": "command", "command": command + "agentapp_userpromptsubmit_hook.py",
                    "timeout": SETTINGS_TIMEOUT,
                }],
            }]}},
        )
        self.assertEqual(script.name, "agentapp_sessionstart_hook.py")


if __name__ == "__main__":
    unittest.main()
