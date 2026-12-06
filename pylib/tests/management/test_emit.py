"""emit: the skill, the AGENTS.md section and the hook, rendered from an app's contract."""

import ast
import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

from agentapp.domain.actor import ActorKind, actor_text
from agentapp.domain.machine import Machine, Transition
from agentapp.management import emit as emit_module
from agentapp.management.base import SubjectArg
from agentapp.management.contract import (
    HumanOnly,
    Launch,
    Launched,
    NoCommand,
    NoLaunch,
    PersonLine,
    app_contract,
)
from agentapp.management.emit import (
    HookCommand,
    HookRules,
    Rendered,
    _body,
    hand_off_reason,
    hook_rules,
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
                c = app_contract(package, "s", Machine((), ()), {}, NoLaunch())
                fields = frontmatter(render_skill(c).content)
                self.assertEqual(fields["name"], name)
                self.assertRegex(fields["name"], r"^[a-z0-9-]{1,64}$")

    def test_a_long_summary_is_cut_so_the_description_stays_within_1024(self) -> None:
        c = app_contract("plan", "word " * 400, Machine((), ()), {}, NoLaunch())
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
        content = render_skill(app_contract("tiny", "tiny", machine, {}, NoLaunch())).content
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
    return app_contract("small", "a small app", machine, specs, launch)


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
        self.assertEqual(hook_rules(app_contract("t", "t", machine, {}, LAUNCH)),
                         HookRules("AGENTAPP_ACTOR", LAUNCH, ()))


def render_rules(c: Any) -> dict[str, Any]:
    """The rules the generated hook reads (``RULES``)."""
    rendered = render_hook(c)
    (line,) = [l for l in rendered.content.splitlines() if l.startswith("RULES = ")]
    return json.loads(ast.literal_eval(line[len("RULES = json.loads("):-1]))  # type: ignore[no-any-return]


def load(c: Any) -> dict[str, Any]:
    """The generated hook, compiled and run as a module into a namespace."""
    rendered = render_hook(c)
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
        rendered = render_hook(self.c)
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
        head = render_hook(self.c).content.split("import json", 1)[0]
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
        rendered = render_hook(self.c)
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
            script.write_text(render_hook(self.c).content)
            done = subprocess.run(
                [sys.executable, "-I", str(script)], input="{broken", capture_output=True,
                text=True, timeout=30,
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(reason_of(json.loads(done.stdout)), "the hook could not read its input")


if __name__ == "__main__":
    unittest.main()
