"""V-7: the built-in commands (init, status, guide, schema, audit) and their envelopes."""

import dataclasses
import importlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from agentapp.domain.outcome import OkRun, Status
from agentapp.domain.plain import plain as plain_of
from agentapp.domain.record import Record, Unapplied, compute_hash, stored
from agentapp.infra.runtime import default_runtime, ledger_path
from agentapp.management import run_command, use_app
from agentapp.management.base import Reads, Unmarked
from agentapp.management.commands import builtin_specs
from agentapp.testing import MemoryLedger, make_test_runtime
from tests.builtin import jsonschema_subset
from tests.runapps import AI, HUMAN, Result, RunAppCase

KEYS = {"status", "command", "actor", "text", "data", "state", "next", "error", "record"}


def made_failed(record: Record) -> Record:
    """``record`` (a call) with its run made to look failed and its hash left as it was."""
    return dataclasses.replace(
        record, entry=dataclasses.replace(record.entry, effect=Unapplied(Status.FAILED))
    )


class BuiltinCase(RunAppCase):
    def human(self, *words: str) -> Result:
        return self.cli(*words, runtime=self.as_human())

    def seed(self) -> None:
        """P-1 proposed; P-2 only drafted."""
        for words in (("new", "P-1"), ("propose", "P-1"), ("new", "P-2")):
            self.assertEqual(self.cli(*words).code, 0)

    def file_runtime(self, environ: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
        project = self.root / "project"
        project.mkdir(exist_ok=True)
        app_dir = self.root / self.package
        return project, default_runtime(project, self.package, app_dir, environ or {})


class EnvelopeSchemaTest(BuiltinCase):
    def schema(self) -> dict:  # type: ignore[type-arg]
        return self.cli("schema").envelope["data"]["envelope"]  # type: ignore[no-any-return]

    def test_every_built_in_envelope_validates_against_the_schema_output(self) -> None:
        self.seed()
        schema = self.schema()
        runs = [
            ("init",), ("status",), ("status", "P-1"), ("status", "nobody"), ("guide",),
            ("emit", "skill"), ("emit", "agents"), ("emit", "hook"), ("schema",), ("audit", "log"), ("audit", "log", "--subject", "P-1", "--tail", "1"),
            ("emit", "hook", "--event", "SessionStart", "--run", "peek"),  # failed: no entry script
            ("emit", "hook", "--event", "UserPromptSubmit"),  # failed: nothing to run
            ("emit", "skill", "--run", "peek"),  # failed: an option for a hook
            ("audit", "why", "P-1"), ("audit", "why", "nobody"), ("audit", "verify"),
            ("audit", "why"), ("audit", "bogus"), ("status", "--help-me"),
        ]
        seen = set()
        for words in runs:
            result = self.cli(*words)
            seen.add(result.envelope["status"])
            self.assertEqual(jsonschema_subset.errors(result.envelope, schema), [], words)
        self.assertEqual(seen, {"ok", "failed", "unusable"})

    def test_a_launched_emit_of_each_kind_of_hook_validates_against_the_schema(self) -> None:
        self.assertEqual(self.launched("init").code, 0)
        schema = self.launched("schema").envelope["data"]["envelope"]
        for words in (
            ("emit", "hook"),
            ("emit", "hook", "--event", "SessionStart", "--run", "peek"),
            ("emit", "hook", "--event", "SessionStart", "--run", "peek", "--matcher", "resume|clear"),
            ("emit", "hook", "--event", "UserPromptSubmit", "--run", "status", "--max-chars", "300"),
        ):
            with self.subTest(words=words):
                result = self.launched(*words)
                self.assertEqual(result.envelope["status"], "ok")
                self.assertEqual(jsonschema_subset.errors(result.envelope, schema), [])

    def test_the_refused_and_failed_shapes_validate_too(self) -> None:
        self.seed()
        schema = self.schema()
        refused = self.cli("approve", "P-1").envelope
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(jsonschema_subset.errors(refused, schema), [])

    def test_a_run_that_creates_a_subject_validates_with_a_null_from(self) -> None:
        schema = self.schema()
        created = self.cli("new", "P-9").envelope
        self.assertIsNone(created["state"]["from"])
        self.assertEqual(jsonschema_subset.errors(created, schema), [])

    def test_the_samples_have_every_kind_of_result_and_every_field_away_from_its_default(
        self,
    ) -> None:
        from typing import get_args

        from agentapp.domain.outcome import Outcome, RunResult
        from agentapp.management.commands.schema import schema_samples

        def away(item: dataclasses.Field, value: object) -> bool:  # type: ignore[type-arg]
            if value in ("", {}, (), None):
                return False
            return item.default is dataclasses.MISSING or value != item.default

        samples = schema_samples()
        for item in dataclasses.fields(Outcome):
            if item.name in ("command", "actor", "result"):
                continue
            with self.subTest(field=item.name):
                self.assertTrue(any(away(item, getattr(s, item.name)) for s in samples))
        for kind in get_args(RunResult):
            results = [s.result for s in samples if isinstance(s.result, kind)]
            with self.subTest(kind=kind.__name__):
                self.assertTrue(results)
            for item in dataclasses.fields(kind):
                with self.subTest(kind=kind.__name__, field=item.name):
                    self.assertTrue(any(away(item, getattr(r, item.name)) for r in results))

    def test_the_schema_has_the_envelope_keys_and_the_status_values(self) -> None:
        schema = self.schema()
        self.assertEqual(set(schema["properties"]), KEYS)
        self.assertEqual(set(schema["required"]), KEYS)
        self.assertEqual(schema["properties"]["status"]["enum"], [s.value for s in Status])
        self.assertEqual(schema["properties"]["state"]["type"], ["object", "null"])

    def test_the_schema_of_a_step_has_argv_params_and_hand_off(self) -> None:
        step = self.schema()["properties"]["next"]["items"]
        self.assertEqual(
            set(step["required"]),
            {"command", "transition", "actor", "allowed", "effect", "argv", "params"},
        )
        self.assertEqual(
            set(step["properties"]),
            {"command", "transition", "actor", "allowed", "effect", "argv", "params",
             "needs", "hand_off"},
        )
        self.assertEqual(step["properties"]["argv"]["items"]["type"], ["object", "string"])
        self.assertEqual(step["properties"]["argv"]["items"]["properties"]["slot"]["type"], "string")
        params = step["properties"]["params"]["items"]
        self.assertEqual(params["properties"]["kind"]["type"], "string")
        self.assertEqual(set(params["required"]), {"kind", "name", "required", "help", "choices"})
        self.assertEqual({"flag", "takes_value"} - set(params["properties"]), set())
        self.assertEqual(params["properties"]["choices"]["type"], ["array", "null"])

    def test_a_run_that_hands_a_step_to_a_human_validates_against_the_schema(self) -> None:
        schema = self.schema()
        for words in (("init",), ("new", "P-1"), ("propose", "P-1")):
            self.assertEqual(self.launched(*words).code, 0)
        refused = self.launched("approve", "P-1").envelope
        self.assertIn("hand_off", refused["next"][0])
        self.assertEqual(jsonschema_subset.errors(refused, schema), [])
        status = self.launched("status").envelope
        self.assertEqual(jsonschema_subset.errors(status, schema), [])

    def test_the_validator_rejects_what_does_not_fit(self) -> None:
        schema = self.schema()
        good = self.cli("status").envelope
        self.assertEqual(jsonschema_subset.errors(good, schema), [])
        self.assertTrue(jsonschema_subset.errors({**good, "status": "maybe"}, schema))
        self.assertTrue(jsonschema_subset.errors({**good, "record": "1"}, schema))
        self.assertTrue(jsonschema_subset.errors({k: v for k, v in good.items() if k != "next"}, schema))
        self.assertTrue(jsonschema_subset.errors({**good, "next": [{"command": 1}]}, schema))

    def test_a_field_added_to_the_envelope_shows_up_in_the_schema(self) -> None:
        from agentapp.management.envelope import to_wire

        def with_warnings(env):  # type: ignore[no-untyped-def]
            return {**to_wire(env), "warnings": ["w"]}

        self.assertNotIn("warnings", self.schema()["properties"])
        with mock.patch("agentapp.management.commands.schema.to_wire", with_warnings):
            schema = self.schema()
        self.assertEqual(schema["properties"]["warnings"]["type"], "array")
        self.assertIn("warnings", schema["required"])

    def test_the_schema_lists_each_commands_arguments(self) -> None:
        data = self.cli("schema").envelope["data"]
        new = data["commands"]["new"]
        self.assertEqual((new["transition"], new["subject_argument"]), ("new", "plan_id"))
        self.assertEqual([a["name"] for a in new["arguments"]], ["plan_id"])
        echo = {a["name"]: a for a in data["commands"]["echo"]["arguments"]}
        self.assertEqual(echo["loud"]["flags"], ["--loud"])
        self.assertTrue(echo["word"]["required"])
        self.assertEqual(
            set(data["builtins"]), {"init", "status", "guide", "emit", "schema", "audit"}
        )
        self.assertIn("action", [a["name"] for a in data["builtins"]["audit"]["arguments"]])

    def test_the_data_has_exactly_the_documented_keys(self) -> None:
        data = self.cli("schema").envelope["data"]
        self.assertEqual(set(data), {"envelope", "commands", "builtins"})
        for table in (data["commands"], data["builtins"]):
            for name, entry in table.items():
                with self.subTest(command=name):
                    self.assertEqual(
                        set(entry), {"help", "transition", "subject_argument", "arguments"}
                    )
                    for argument in entry["arguments"]:
                        self.assertEqual(set(argument), {"name", "flags", "required", "help"})
                        self.assertIsInstance(argument["flags"], list)
        self.assertIsNone(data["commands"]["echo"]["transition"])
        self.assertIsNone(data["commands"]["echo"]["subject_argument"])


class InitTest(BuiltinCase):
    def test_init_creates_the_state_and_a_second_init_changes_nothing_but_records(self) -> None:
        ledger = MemoryLedger(present=False)
        runtime = make_test_runtime(actor=AI, ledger=ledger)
        before = self.cli("status", runtime=runtime)
        self.assertEqual(before.envelope["status"], "unusable")
        self.assertIn("init", before.envelope["error"]["fix"])
        first = self.cli("init", runtime=runtime)
        self.assertEqual((first.code, first.envelope["data"]["created"]), (0, True))
        self.assertEqual((ledger.present, len(ledger.stored)), (True, 1))
        second = self.cli("init", runtime=runtime)
        self.assertEqual((second.code, second.envelope["data"]["created"]), (0, False))
        self.assertEqual([stored(r).invocation.command for r in ledger.stored], ["init", "init"])
        self.assertEqual(self.cli("status", runtime=runtime).code, 0)

    def test_the_data_is_the_app_and_whether_the_state_was_created(self) -> None:
        self.assertEqual(
            self.cli("init").envelope["data"], {"app": self.package, "created": True}
        )

    def test_init_makes_the_state_directory_of_a_file_ledger_and_is_repeatable(self) -> None:
        project, runtime = self.file_runtime()
        path = ledger_path(project, self.package)
        self.assertFalse(path.parent.exists())
        self.assertEqual(self.cli("init", runtime=runtime).code, 0)
        self.assertEqual(path.read_bytes().count(b"\n"), 1)
        self.assertEqual(self.cli("init", runtime=runtime).code, 0)
        self.assertEqual(path.read_bytes().count(b"\n"), 2)
        self.assertEqual(self.cli("audit", "verify", runtime=runtime).code, 0)


class StatusGuideTest(BuiltinCase):
    def test_status_lists_subjects_with_their_state_and_what_is_allowed_now(self) -> None:
        self.seed()
        data = self.cli("status").envelope["data"]
        by_subject = {s["subject"]: s for s in data["subjects"]}
        self.assertEqual({k: v["state"] for k, v in by_subject.items()}, {"P-1": "proposed", "P-2": "draft"})
        approve = by_subject["P-1"]["next"][0]
        self.assertEqual(
            (approve["command"], approve["allowed"], approve["needs"]), ("approve P-1", False, "human")
        )
        propose = by_subject["P-2"]["next"][0]
        self.assertEqual((propose["command"], propose["allowed"]), ("propose P-2", True))
        self.assertEqual([s["command"] for s in data["new"]], ["new"])

    def test_status_for_one_subject_and_for_a_human(self) -> None:
        self.seed()
        result = self.human("status", "P-1")
        subjects = result.envelope["data"]["subjects"]
        self.assertEqual([s["subject"] for s in subjects], ["P-1"])
        self.assertTrue(subjects[0]["next"][0]["allowed"])
        self.assertIn("P-1: proposed", result.envelope["text"])

    def test_status_of_an_unknown_subject_fails_and_still_records(self) -> None:
        result = self.cli("status", "nobody")
        self.assertEqual((result.code, result.envelope["status"]), (1, "failed"))
        self.assertEqual(len(self.ledger.stored), 1)

    def test_status_with_no_subjects_says_so(self) -> None:
        result = self.cli("status")
        self.assertEqual(result.envelope["data"]["subjects"], [])
        self.assertEqual(result.envelope["text"], "no subjects yet")

    def test_guide_lists_states_and_transitions_in_work_order_with_commands_and_actors(self) -> None:
        data = self.cli("guide").envelope["data"]
        self.assertEqual(data["states"], ["draft", "proposed", "approved"])
        rows = {r["transition"]: r for r in data["transitions"]}
        self.assertEqual([r["transition"] for r in data["transitions"]], ["new", "propose", "approve"])
        self.assertEqual(
            rows["approve"]["who"], {"kind": "human_only", "hand_off": {"kind": "no_launch"}}
        )
        self.assertEqual(rows["propose"]["who"], {"kind": "open", "actors": ["ai", "human"]})
        self.assertEqual(rows["propose"]["taken_by"], ["propose"])
        self.assertEqual(rows["approve"]["argv"], ["approve", {"slot": "plan_id"}])
        self.assertEqual(rows["new"]["from"], [])
        self.assertIsNone(data["launch"])
        self.assertEqual(data["actor"]["env_var"], "AGENTAPP_ACTOR")
        self.assertEqual(data["package"], self.package)
        self.assertIn("echo", [o["name"] for o in data["others"]])
        text = self.cli("guide").envelope["text"]
        self.assertIn("approve: proposed -> approved [human only] via approve", text)
        self.assertIn("new: (new) -> draft", text)
        self.assertNotIn("hand off:", text)  # no launch: no line to hand over

    def test_guide_text_and_data_carry_the_hand_off_when_the_app_was_launched(self) -> None:
        self.assertEqual(self.launched("init").code, 0)
        envelope = self.launched("guide").envelope
        rows = {r["transition"]: r for r in envelope["data"]["transitions"]}
        line = rows["approve"]["who"]["hand_off"]
        self.assertEqual(line["kind"], "person_line")
        self.assertTrue(line["text"].endswith('approve "<plan_id>"'), line["text"])
        self.assertEqual(envelope["data"]["launch"]["entry"], str(self.script.resolve()))
        lines = envelope["text"].splitlines()
        at = next(i for i, text in enumerate(lines) if text.startswith("approve:"))
        self.assertEqual(lines[at + 1], f"  hand off: {line['text']}")
        self.assertFalse(lines[at - 1].startswith("  hand off"))  # propose is open to an AI


class EmitTest(BuiltinCase):
    def test_each_target_is_ok_with_its_file_name_content_and_notes(self) -> None:
        filenames = {"skill": "SKILL.md", "agents": "AGENTS-section.md", "hook": "agentapp_hook.py"}
        for target, filename in filenames.items():
            with self.subTest(target=target):
                result = self.cli("emit", target)
                self.assertEqual((result.code, result.envelope["status"]), (0, "ok"))
                data = result.envelope["data"]
                self.assertEqual(set(data), {"target", "filename", "content", "notes", "settings"})
                self.assertEqual((data["target"], data["filename"]), (target, filename))
                self.assertTrue(data["content"])
                self.assertEqual(result.envelope["text"], data["notes"])
                self.assertIn("jq -r .data.content", data["notes"])

    def test_each_target_goes_through_run_command_and_leaves_a_record(self) -> None:
        with use_app(self.package, runtime=self.runtime):
            for target in ("skill", "agents", "hook"):
                with self.subTest(target=target):
                    outcome = run_command("emit", target)
                    self.assertIsInstance(outcome.result, OkRun)
                    self.assertEqual(outcome.result.data["target"], target)  # type: ignore[union-attr]
                    self.assertIsNotNone(outcome.record)
        self.assertEqual(len(self.ledger.stored), 3)

    def test_the_contract_of_the_app_is_in_what_it_emits(self) -> None:
        skill = self.cli("emit", "skill").envelope["data"]["content"]
        self.assertIn("| approve | proposed | approved | human only | `approve \"<plan_id>\"` |", skill)
        self.assertIn("no line is available", skill)  # an injected runtime has no launch
        agents = self.cli("emit", "agents").envelope["data"]["content"]
        self.assertTrue(agents.startswith(f"## {self.package}\n"))
        hook = self.cli("emit", "hook").envelope["data"]["content"]
        self.assertIn('"entry": null', hook)

    def test_a_launched_app_emits_its_hand_off_lines_and_the_entry_for_the_hook(self) -> None:
        self.assertEqual(self.launched("init").code, 0)
        skill = self.launched("emit", "skill").envelope["data"]["content"]
        self.assertIn(f"python3 -I {self.script.resolve()} approve \"<plan_id>\"", skill)
        hook = self.launched("emit", "hook").envelope["data"]["content"]
        self.assertIn('"entry": "manage.py"', hook)
        self.assertIn('"command": "approve"', hook)

    def test_the_summary_is_the_first_line_of_the_package_docstring_or_its_name(self) -> None:
        def description() -> str:
            skill = self.cli("emit", "skill").envelope["data"]["content"]
            line = next(l for l in skill.splitlines() if l.startswith("description: "))
            return json.loads(line[len("description: "):])  # type: ignore[no-any-return]

        self.assertEqual(
            description(), f"Use when working with the {self.package} app: {self.package}"
        )
        init = self.root / self.package / "__init__.py"
        init.write_text('"""\nA tiny app for tests.\n\nMore about it.\n"""\n')
        importlib.invalidate_caches()
        sys.modules.pop(self.package, None)
        self.assertEqual(
            description(), f"Use when working with the {self.package} app: A tiny app for tests."
        )

    def test_a_skill_and_a_section_have_no_settings_and_the_guard_has_one_entry(self) -> None:
        for target in ("skill", "agents"):
            self.assertIsNone(self.cli("emit", target).envelope["data"]["settings"], target)
        settings = self.cli("emit", "hook").envelope["data"]["settings"]
        (group,) = settings["hooks"]["PreToolUse"]
        self.assertEqual(group["matcher"], "Bash")
        (hook,) = group["hooks"]
        self.assertEqual(set(hook), {"type", "command", "timeout"})
        self.assertEqual(
            hook["command"], 'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/agentapp_hook.py'
        )

    def test_a_launched_app_emits_a_context_hook_that_runs_its_read_command(self) -> None:
        self.assertEqual(self.launched("init").code, 0)
        result = self.launched("emit", "hook", "--event", "SessionStart", "--run", "peek")
        self.assertEqual((result.code, result.envelope["status"]), (0, "ok"))
        data = result.envelope["data"]
        self.assertEqual(data["filename"], "agentapp_sessionstart_hook.py")
        self.assertIn('"argv": ["python3", "-I", ' + json.dumps(str(self.script.resolve())), data["content"])
        self.assertIn('"peek"]', data["content"])
        self.assertEqual(list(data["settings"]["hooks"]), ["SessionStart"])
        (group,) = data["settings"]["hooks"]["SessionStart"]
        self.assertNotIn("matcher", group)
        prompt = self.launched("emit", "hook", "--event", "UserPromptSubmit", "--run", "status")
        self.assertEqual(prompt.envelope["data"]["filename"], "agentapp_userpromptsubmit_hook.py")
        some = self.launched(
            "emit", "hook", "--event", "SessionStart", "--run", "peek", "--matcher", "startup|resume"
        )
        (group,) = some.envelope["data"]["settings"]["hooks"]["SessionStart"]
        self.assertEqual(group["matcher"], "resume|startup")

    def test_a_hook_that_cannot_be_made_is_a_failed_run_that_says_how_to_fix_it(self) -> None:
        self.assertEqual(self.launched("init").code, 0)
        cases = (
            (("hook", "--event", "SessionStart"), "needs --run"),
            (("hook", "--event", "SessionStart", "--run", "nope"), "'nope'"),
            (("hook", "--event", "SessionStart", "--run", "init"), "'init'"),
            (("hook", "--event", "SessionStart", "--run", "hello"), "'hello'"),
            (("hook", "--event", "SessionStart", "--run", "lookup"), "'lookup'"),
            (("hook", "--event", "SessionStart", "--run", "audit"), "'audit'"),
            (("hook", "--event", "SessionStart", "--run", "peek", "--matcher", "bogus"), "'bogus'"),
            (("hook", "--event", "UserPromptSubmit", "--run", "peek", "--matcher", "x"), "no --matcher"),
            (("hook", "--event", "SessionStart", "--run", "peek", "--max-chars", "5"), "too small"),
            (("hook", "--run", "peek"), "takes no --run"),
            (("skill", "--event", "SessionStart"), "takes no --event"),
        )
        for words, what in cases:
            with self.subTest(words=words):
                result = self.launched("emit", *words)
                self.assertEqual((result.code, result.envelope["status"]), (1, "failed"))
                error = result.envelope["error"]
                self.assertIn(what, error["what"])
                self.assertTrue(error["why"] and error["fix"])
                self.assertEqual(result.envelope["data"], {})
        fix = self.launched("emit", "hook", "--event", "SessionStart", "--run", "hello")
        self.assertIn("@for_ai(reads=True)", fix.envelope["error"]["fix"])

    def test_a_context_hook_needs_the_entry_script(self) -> None:
        result = self.cli("emit", "hook", "--event", "SessionStart", "--run", "peek")
        self.assertEqual((result.code, result.envelope["status"]), (1, "failed"))
        self.assertIn("entry script", result.envelope["error"]["what"])
        self.assertEqual(len(self.ledger.stored), 1)  # a failed emit is recorded too

    def test_an_unknown_event_or_a_limit_that_is_not_a_number_is_an_argument_error(self) -> None:
        for words in (("hook", "--event", "Bogus"), ("hook", "--max-chars", "many")):
            with self.subTest(words=words):
                result = self.cli("emit", *words)
                self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))

    def test_an_unknown_target_is_an_argument_error(self) -> None:
        result = self.cli("emit", "bogus")
        self.assertEqual((result.code, result.envelope["status"]), (2, "unusable"))
        self.assertIn("invalid choice", result.envelope["error"]["why"])
        self.assertEqual(self.cli("emit").code, 2)
        with use_app(self.package, runtime=self.runtime):
            self.assertEqual(run_command("emit", "bogus").status, Status.UNUSABLE)


class ReadsTest(BuiltinCase):
    def test_only_the_built_ins_that_only_read_say_so(self) -> None:
        roles = {name: spec.role for name, spec in builtin_specs().items()}
        self.assertEqual(
            {name for name, role in roles.items() if role == Reads()},
            {"audit", "guide", "schema", "status"},
        )
        self.assertEqual(
            {name for name, role in roles.items() if role == Unmarked()}, {"emit", "init"}
        )

    def test_the_guide_says_which_commands_of_the_app_only_read(self) -> None:
        others = {o["name"]: o["reads"] for o in self.cli("guide").envelope["data"]["others"]}
        self.assertIs(others["peek"], True)
        self.assertIs(others["lookup"], True)
        self.assertIs(others["echo"], False)
        self.assertIs(others["hello"], False)
        self.assertNotIn("status", others)  # a built-in is not one of the app's commands


class AuditTest(BuiltinCase):
    def test_log_lists_records_and_filters_by_subject_and_tail(self) -> None:
        self.seed()
        everything = self.cli("audit", "log").envelope["data"]
        self.assertEqual(len(everything["records"]), 3)  # the log run itself is recorded after
        only = self.cli("audit", "log", "--subject", "P-1").envelope["data"]["records"]
        self.assertEqual([r["transition"]["transition"] for r in only], ["new", "propose"])
        last = self.cli("audit", "log", "--tail", "2").envelope["data"]["records"]
        self.assertEqual([r["seq"] for r in last], [4, 5])
        self.assertEqual(self.cli("audit", "log", "--tail", "0").envelope["data"]["records"], [])

    def test_why_gives_who_when_and_version_and_marks_a_different_version(self) -> None:
        self.cli("new", "P-1")
        old = make_test_runtime(actor=AI, ledger=self.ledger, version="v1", time="2026-01-01T00:00:00Z")
        self.cli("propose", "P-1", runtime=old)
        newer = make_test_runtime(actor=HUMAN, ledger=self.ledger, version="v2", time="2026-02-02T00:00:00Z")
        self.cli("approve", "P-1", runtime=newer)
        result = self.cli("audit", "why", "P-1", runtime=newer)
        history = result.envelope["data"]["history"]
        self.assertEqual([h["transition"] for h in history], ["new", "propose", "approve"])
        self.assertEqual([h["app_version"] for h in history], ["test-version", "v1", "v2"])
        self.assertEqual([h["version_differs"] for h in history], [True, True, False])
        self.assertEqual((history[2]["actor"], history[2]["time"]), (str(HUMAN), "2026-02-02T00:00:00Z"))
        self.assertEqual((history[2]["from"], history[2]["to"]), ("proposed", "approved"))
        self.assertIn("differs from now", result.envelope["text"])

    def test_why_needs_a_subject_that_has_a_history(self) -> None:
        missing = self.cli("audit", "why")
        self.assertEqual((missing.code, missing.envelope["status"]), (2, "unusable"))
        unknown = self.cli("audit", "why", "nobody")
        self.assertEqual((unknown.code, unknown.envelope["status"]), (1, "failed"))

    def test_verify_on_a_sound_ledger_is_ok_and_recorded(self) -> None:
        self.seed()
        result = self.cli("audit", "verify")
        data = result.envelope["data"]
        self.assertEqual((result.code, data["ok"], data["records"]), (0, True, 3))
        self.assertEqual((result.envelope["record"], len(self.ledger.stored)), (4, 4))
        self.assertEqual(data["head"], self.ledger.stored[2].hash)

    def test_verify_on_a_tampered_record_fails_with_its_number_and_appends_nothing(self) -> None:
        self.seed()
        self.ledger.stored[1] = made_failed(self.ledger.stored[1])
        result = self.cli("audit", "verify")
        envelope = result.envelope
        self.assertEqual((result.code, envelope["status"]), (1, "failed"))
        self.assertEqual((envelope["data"]["ok"], envelope["data"]["broken_record"]), (False, 2))
        self.assertIn("record 2", envelope["error"]["what"])
        self.assertIsNone(envelope["record"])
        self.assertEqual(len(self.ledger.stored), 3)
        other = self.cli("status")  # every other command still stops (R14)
        self.assertEqual((other.code, other.envelope["status"]), (2, "unusable"))

    def test_verify_on_a_file_ledger_with_a_cut_short_last_line_names_the_line(self) -> None:
        project, runtime = self.file_runtime()
        path = ledger_path(project, self.package)
        for words in (("init",), ("new", "P-1"), ("propose", "P-1")):
            self.assertEqual(self.cli(*words, runtime=runtime).code, 0)
        path.write_bytes(path.read_bytes()[:-40])
        cut = path.read_bytes()
        result = self.cli("audit", "verify", runtime=runtime)
        self.assertEqual((result.code, result.envelope["status"]), (1, "failed"))
        self.assertEqual(result.envelope["data"], {"ok": False, "broken_line": 3})
        self.assertIn("line 3", result.envelope["error"]["what"])
        self.assertIsNone(result.envelope["record"])
        self.assertEqual(path.read_bytes(), cut)  # not one byte appended
        self.assertEqual(self.cli("status", runtime=runtime).code, 2)

    def test_verify_on_a_file_ledger_with_a_tampered_line_names_the_record(self) -> None:
        project, runtime = self.file_runtime()
        path: Path = ledger_path(project, self.package)
        for words in (("init",), ("new", "P-1")):
            self.cli(*words, runtime=runtime)
        path.write_bytes(path.read_bytes().replace(b'"status":"ok"', b'"status":"failed"', 1))
        tampered = path.read_bytes()
        result = self.cli("audit", "verify", runtime=runtime)
        self.assertEqual(result.envelope["data"]["broken_record"], 1)
        self.assertEqual(path.read_bytes(), tampered)

    def test_verify_names_the_line_of_a_pair_no_record_has_even_with_a_fresh_hash(self) -> None:
        """Declared: such a line is not a record. Before, a last line rewritten this way
        with its hash made again passed verify."""
        project, runtime = self.file_runtime()
        path: Path = ledger_path(project, self.package)
        for words in (("init",), ("new", "P-1")):
            self.assertEqual(self.cli(*words, runtime=runtime).code, 0)
        *kept, last = path.read_bytes().split(b"\n")[:-1]
        raw = json.loads(last)
        self.assertIsNotNone(raw["transition"])
        raw["status"] = "refused"  # a refused run that applied a transition
        raw["hash"] = compute_hash({k: v for k, v in raw.items() if k != "hash"})
        line = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        path.write_bytes(b"\n".join([*kept, line.encode()]) + b"\n")
        tampered = path.read_bytes()
        result = self.cli("audit", "verify", runtime=runtime)
        self.assertEqual((result.code, result.envelope["status"]), (1, "failed"))
        self.assertEqual(result.envelope["data"], {"ok": False, "broken_line": 2})
        self.assertEqual(path.read_bytes(), tampered)
        self.assertEqual(self.cli("status", runtime=runtime).code, 2)


class AuditWireTest(BuiltinCase):
    """The data of each audit action has one form, named by a DTO."""

    def test_log_data_is_the_records_and_their_total(self) -> None:
        self.seed()
        data = self.cli("audit", "log", "--tail", "1").envelope["data"]
        self.assertEqual(set(data), {"records", "total"})
        self.assertEqual(data["total"], 3)
        self.assertIsInstance(data["records"], list)
        self.assertEqual(data["records"], [self.ledger.stored[2].to_dict()])

    def test_a_why_entry_has_exactly_its_wire_keys(self) -> None:
        self.seed()
        data = self.cli("audit", "why", "P-1").envelope["data"]
        self.assertEqual(set(data), {"subject", "history"})
        self.assertEqual(data["subject"], "P-1")
        self.assertEqual(
            set(data["history"][0]),
            {"record", "actor", "time", "command", "transition", "from", "to", "app_version",
             "version_differs"},
        )
        self.assertEqual([h["record"] for h in data["history"]], [1, 2])

    def test_a_sound_chain_has_a_head_and_a_broken_one_has_the_broken_record(self) -> None:
        from agentapp.domain.plain import plain
        from agentapp.management.commands.audit import BrokenWire, VerifiedWire

        self.seed()
        self.assertEqual(
            set(self.cli("audit", "verify").envelope["data"]), {"ok", "records", "head"}
        )
        self.assertEqual(
            plain(VerifiedWire(3, None)), {"ok": True, "records": 3, "head": None}
        )
        self.assertEqual(
            plain(BrokenWire(3, 2)), {"ok": False, "records": 3, "broken_record": 2}
        )
        self.ledger.stored[1] = made_failed(self.ledger.stored[1])
        broken = self.cli("audit", "verify").envelope["data"]
        # The first verify was recorded, so the ledger now holds 4 records.
        self.assertEqual(broken, {"ok": False, "records": 4, "broken_record": 2})

    def test_check_chain_answers_a_variant_that_has_only_what_it_can_have(self) -> None:
        from agentapp.app.audit import Broken, Verified, check_chain
        from agentapp.management.commands.audit import _verify_wire

        self.seed()
        records = tuple(self.ledger.stored)
        self.assertEqual(check_chain(records), Verified(3, records[-1].hash))
        self.assertEqual(check_chain(()), Verified(0, None))
        self.assertEqual(
            plain_of(_verify_wire(check_chain(()))), {"ok": True, "records": 0, "head": None}
        )
        broken = made_failed(records[1])
        self.assertEqual(check_chain((records[0], broken, records[2])), Broken(3, 2))

    def test_the_data_of_an_unreadable_ledger_is_the_line_and_the_ok_tag(self) -> None:
        from agentapp.app.run import UnreadableWire

        self.assertEqual(plain_of(UnreadableWire(3)), {"ok": False, "broken_line": 3})
        with self.assertRaises(TypeError):
            UnreadableWire(3, True)  # type: ignore[call-arg]

    def test_the_ok_tag_cannot_be_passed(self) -> None:
        from agentapp.management.commands.audit import BrokenWire, VerifiedWire

        with self.assertRaises(TypeError):
            VerifiedWire(3, None, False)  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            BrokenWire(3, 2, True)  # type: ignore[call-arg]


class HelpTest(BuiltinCase):
    def test_help_lists_app_commands_in_machine_order_then_built_ins_with_their_help(self) -> None:
        out = self.cli("--help").out
        positions = [out.index(f"  {name} ") for name in ("new", "propose", "approve")]
        self.assertEqual(positions, sorted(positions))
        builtins = [
            out.index(f"  {name} ") for name in ("audit", "emit", "guide", "init", "schema", "status")
        ]
        self.assertEqual(builtins, sorted(builtins))
        self.assertLess(out.index("  requires "), builtins[0])  # app commands before built-ins
        self.assertIn("(built-in)", out)
        self.assertIn("Read the ledger", out)

    def test_a_built_in_help_flag_runs_nothing_and_leaves_no_record(self) -> None:
        for name in ("init", "status", "guide", "emit", "schema", "audit"):
            result = self.cli(name, "--help")
            self.assertEqual(result.code, 0)
            self.assertEqual(len(self.ledger.stored), 0)


if __name__ == "__main__":
    unittest.main()
