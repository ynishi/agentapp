"""The envelope: what a run prints, and the form of each next step in it."""

import json
import shlex
import unittest
from pathlib import Path

from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Transition
from agentapp.domain.outcome import (
    AppliedRun,
    ErrorInfo,
    FailedRun,
    NextStep,
    OkRun,
    Outcome,
    RefusedRun,
    StateChange,
    Status,
    UnusableRun,
)
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor, StepVerdict
from agentapp.infra.actor_env import ENV_VAR
from agentapp.management.base import SubjectArg
from agentapp.management.contract import (
    Launch,
    Launched,
    Literal,
    NoCommand,
    NoLaunch,
    PersonLine,
    Slot,
    SubjectWord,
)
from agentapp.management.envelope import (
    HumanStep,
    MayTake,
    OtherActorStep,
    dumps,
    envelope,
    envelope_fields,
    step_view,
    step_wire,
    to_wire,
)
from agentapp.management.registry import ArgumentSpec, CommandSpec, MovesBy, TiedTo
from tests.runapps import HUMAN, RunAppCase

LAUNCH = Launch(Path("/work/app/manage.py"), Path("/work/app"))

APPROVE = CommandSpec(
    "approve", "", (
        ArgumentSpec("plan_id", (), True, "the plan", True, None),
        ArgumentSpec("reason", ("--reason",), True, "why", True, None),
        ArgumentSpec("mode", ("--mode",), False, "how", True, ("fast", "slow")),
        ArgumentSpec("force", ("--force",), False, "skip checks", False, None),
    ), TiedTo(
        Transition("approve", ("proposed",), "approved", frozenset({ActorKind.HUMAN})),
        MovesBy(SubjectArg("plan_id")),
    ),
)
SPECS = {"approve": APPROVE}

BOTH = (ActorKind.AI, ActorKind.HUMAN)
HUMAN_ONLY = (ActorKind.HUMAN,)


NEEDS_HUMAN = NeedsHuman("'approve' needs a human decision")
NOT_FOR_ACTOR = NotForActor("'approve' is for human, not ai")


def step(
    verdict: StepVerdict = Allowed(), subject: str | None = "P-1",
    actors: tuple[ActorKind, ...] = HUMAN_ONLY,
) -> NextStep:
    return NextStep("approve", subject, actors, "proposed -> approved", verdict)


class StepWireTest(unittest.TestCase):
    def wire(self, next_step: NextStep, launch: Launched = LAUNCH) -> dict:  # type: ignore[type-arg]
        return step_wire(step_view(next_step, SPECS, launch))

    def test_a_step_keeps_the_keys_it_always_had_and_adds_argv_and_params(self) -> None:
        wire = self.wire(step(Allowed()))
        self.assertEqual(
            set(wire), {"command", "transition", "actor", "allowed", "effect", "argv", "params"}
        )
        self.assertEqual(
            (wire["command"], wire["transition"], wire["actor"], wire["allowed"], wire["effect"]),
            ("approve P-1", "approve", "human", True, "proposed -> approved"),
        )

    def test_argv_is_the_name_and_the_words_with_a_slot_as_an_object(self) -> None:
        self.assertEqual(
            self.wire(step(Allowed()))["argv"],
            ["approve", "P-1", "--reason", {"slot": "reason"}],
        )
        self.assertEqual(
            self.wire(step(Allowed(), subject=None))["argv"],
            ["approve", {"slot": "plan_id"}, "--reason", {"slot": "reason"}],
        )

    def test_params_are_positional_or_option_with_their_keys(self) -> None:
        positional, reason, mode, force = self.wire(step(Allowed()))["params"]
        self.assertEqual(
            positional,
            {"kind": "positional", "name": "plan_id", "required": True, "help": "the plan",
             "choices": None},
        )
        self.assertEqual(
            reason,
            {"kind": "option", "name": "reason", "flag": "--reason", "required": True,
             "takes_value": True, "help": "why", "choices": None},
        )
        self.assertEqual((mode["choices"], mode["required"]), (["fast", "slow"], False))
        self.assertEqual((force["takes_value"], force["required"]), (False, False))

    def test_needs_and_hand_off_are_there_only_for_a_step_that_needs_a_human(self) -> None:
        verdicts: dict[str, StepVerdict] = {"allowed": Allowed(), "actor kind": NOT_FOR_ACTOR}
        for label, verdict in verdicts.items():
            with self.subTest(verdict=label):
                wire = self.wire(step(verdict))
                self.assertNotIn("needs", wire)
                self.assertNotIn("hand_off", wire)
        self.assertTrue(self.wire(step(Allowed()))["allowed"])
        self.assertFalse(self.wire(step(NOT_FOR_ACTOR))["allowed"])
        wire = self.wire(step(NEEDS_HUMAN))
        self.assertEqual((wire["needs"], wire["allowed"]), ("human", False))
        self.assertEqual(
            wire["hand_off"],
            f'cd /work/app && {ENV_VAR}=human:"<name>" python3 -I /work/app/manage.py '
            'approve P-1 --reason "<reason>"',
        )

    def test_without_a_launch_there_is_no_hand_off_but_still_needs(self) -> None:
        wire = self.wire(step(NEEDS_HUMAN), launch=NoLaunch())
        self.assertEqual(wire["needs"], "human")
        self.assertNotIn("hand_off", wire)

    def test_actor_is_the_one_kind_or_any(self) -> None:
        self.assertEqual(self.wire(step(Allowed(), actors=HUMAN_ONLY))["actor"], "human")
        self.assertEqual(self.wire(step(Allowed(), actors=(ActorKind.AI,)))["actor"], "ai")
        self.assertEqual(self.wire(step(Allowed(), actors=BOTH))["actor"], "any")

    def test_a_transition_with_no_command_is_named_with_no_words(self) -> None:
        view = step_view(NextStep("ghost", "P-1", BOTH, "a -> b"), SPECS, LAUNCH)
        self.assertEqual((view.command, view.argv, view.params), ("ghost", (Literal("ghost"),), ()))

    def test_a_human_step_no_command_takes_gets_no_hand_off_line(self) -> None:
        ghost = NextStep("ghost", "P-1", HUMAN_ONLY, "a -> b", NEEDS_HUMAN)
        wire = step_wire(step_view(ghost, SPECS, LAUNCH))
        self.assertEqual(wire["needs"], "human")
        self.assertNotIn("hand_off", wire)

    def test_the_view_holds_typed_words(self) -> None:
        view = step_view(step(Allowed(), subject="P-1"), SPECS, LAUNCH)
        self.assertEqual(
            view.argv, (Literal("approve"), SubjectWord("P-1"), Literal("--reason"), Slot("reason"))
        )
        self.assertEqual(view.access, MayTake())

    def test_a_human_actors_own_step_is_one_it_may_take_and_has_no_hand_off(self) -> None:
        view = step_view(step(Allowed()), SPECS, LAUNCH)
        self.assertEqual(view.access, MayTake())
        wire = step_wire(view)
        self.assertNotIn("hand_off", wire)
        self.assertNotIn("needs", wire)

    def test_an_ai_actors_human_only_step_has_the_line(self) -> None:
        view = step_view(step(NEEDS_HUMAN), SPECS, LAUNCH)
        line = (
            f'cd /work/app && {ENV_VAR}=human:"<name>" python3 -I /work/app/manage.py '
            'approve P-1 --reason "<reason>"'
        )
        self.assertEqual(view.access, HumanStep(PersonLine(line)))
        self.assertEqual(step_wire(view)["hand_off"], line)

    def test_a_step_for_another_actor_carries_no_message_and_no_line(self) -> None:
        view = step_view(step(NOT_FOR_ACTOR, actors=(ActorKind.AI,)), SPECS, LAUNCH)
        self.assertEqual(view.access, OtherActorStep())
        wire = step_wire(view)
        self.assertEqual(wire["allowed"], False)
        self.assertNotIn("needs", wire)
        self.assertNotIn("hand_off", wire)

    def test_the_access_says_why_there_is_no_line(self) -> None:
        ghost = NextStep("ghost", "P-1", HUMAN_ONLY, "a -> b", NEEDS_HUMAN)
        self.assertEqual(step_view(ghost, SPECS, LAUNCH).access, HumanStep(NoCommand()))
        self.assertEqual(
            step_view(step(NEEDS_HUMAN), SPECS, NoLaunch()).access, HumanStep(NoLaunch())
        )
        self.assertEqual(step_view(step(Allowed(), actors=BOTH), SPECS, LAUNCH).access, MayTake())


def ok(text: str = "", data: dict | None = None) -> OkRun:  # type: ignore[type-arg]
    return OkRun(text, {} if data is None else data)


class EnvelopeTest(unittest.TestCase):
    def outcome(self) -> Outcome:
        return Outcome(
            "approve", "ai:bot",
            AppliedRun("text", {"b": 1, "a": 2}, StateChange("P-1", "proposed", "approved")),
            (step(NEEDS_HUMAN), step(Allowed(), actors=BOTH)), 12,
        )

    def test_r9_dumps_is_one_sorted_deterministic_object(self) -> None:
        text = dumps(envelope(self.outcome(), SPECS, LAUNCH))
        self.assertEqual(text, dumps(envelope(self.outcome(), SPECS, LAUNCH)))
        self.assertNotIn("\n", text)
        parsed = json.loads(text)
        self.assertEqual(list(parsed), sorted(parsed))
        self.assertEqual(
            set(parsed),
            {"status", "command", "actor", "text", "data", "state", "next", "error", "record"},
        )
        self.assertEqual(parsed["state"], {"from": "proposed", "subject": "P-1", "to": "approved"})
        self.assertEqual([s["actor"] for s in parsed["next"]], ["human", "any"])
        self.assertEqual((parsed["record"], parsed["error"]), (12, None))

    def test_a_bare_outcome_has_null_state_and_error_and_no_steps(self) -> None:
        wire = to_wire(envelope(Outcome("c", "ai:bot", ok()), {}, NoLaunch()))
        self.assertEqual(
            wire,
            {"status": "ok", "command": "c", "actor": "ai:bot", "text": "", "data": {},
             "state": None, "next": [], "error": None, "record": None},
        )

    def test_an_applied_run_is_ok_with_its_state_change(self) -> None:
        applied = AppliedRun("t", {"k": 1}, StateChange("P-1", None, "draft"))
        wire = to_wire(envelope(Outcome("c", "ai:bot", applied), {}, NoLaunch()))
        self.assertEqual(
            (wire["status"], wire["text"], wire["data"], wire["state"], wire["error"]),
            ("ok", "t", {"k": 1}, {"subject": "P-1", "from": None, "to": "draft"}, None),
        )

    def test_each_kind_of_result_fills_the_keys_it_lacks_with_empty_values(self) -> None:
        error = ErrorInfo.refused("what", "why", "fix")
        for result, data in (
            (RefusedRun(error), {}), (FailedRun(error, 3, {"ok": False}), {"ok": False}),
            (UnusableRun(error), {}),
        ):
            with self.subTest(result=type(result).__name__):
                wire = to_wire(envelope(Outcome("c", "ai:bot", result), {}, NoLaunch()))
                self.assertEqual(wire["status"], result.STATUS.value)
                self.assertEqual((wire["text"], wire["data"], wire["state"]), ("", data, None))
                self.assertEqual(wire["error"]["dont"], list(error.dont))

    def test_non_ascii_text_is_kept_and_nan_is_refused(self) -> None:
        text = dumps(envelope(Outcome("c", "ai:bot", ok("é")), {}, NoLaunch()))
        self.assertIn("é", text)
        bad = Outcome("c", "ai:bot", ok(data={"x": float("nan")}))
        with self.assertRaises(ValueError):
            dumps(envelope(bad, {}, NoLaunch()))

    def test_the_envelope_holds_the_views_of_the_steps(self) -> None:
        env = envelope(self.outcome(), SPECS, LAUNCH)
        self.assertEqual([type(v.access) for v in env.next], [HumanStep, MayTake])
        self.assertEqual(env.next[0], step_view(step(NEEDS_HUMAN), SPECS, LAUNCH))


class EnvelopeFieldsTest(unittest.TestCase):
    def test_every_field_of_the_envelope_in_its_order(self) -> None:
        wire = to_wire(envelope(Outcome("c", "ai:bot", ok()), {}, NoLaunch()))
        self.assertEqual([n.name for n in envelope_fields()], list(wire))
        self.assertIn("command", [n.name for n in envelope_fields()])

    def test_what_the_metadata_says_of_each(self) -> None:
        notes = {n.name: n for n in envelope_fields()}
        for status in Status:
            self.assertIn(f"`{status.value}`", notes["status"].describe)
        self.assertEqual(notes["command"].describe, "the command that ran")
        self.assertEqual([p.name for p in notes["next"].parts], ["allowed", "needs"])
        self.assertEqual([p.name for p in notes["error"].parts], ["fix", "dont"])
        self.assertEqual((notes["actor"].describe, notes["actor"].parts), ("", ()))
        self.assertEqual([n.name for n in envelope_fields() if n.read_first], ["status", "next"])


class LaunchedRunTest(RunAppCase):
    """Where the hand-off line comes from: how the run was started."""

    def hand_off(self) -> str:
        return (
            f"cd {shlex.quote(str(self.project.resolve()))} && {ENV_VAR}=human:\"<name>\" "
            f"python3 -I {shlex.quote(str(self.script.resolve()))} approve P-1"
        )

    def reach_proposed(self) -> None:
        for words in (("init",), ("new", "P-1"), ("propose", "P-1")):
            self.assertEqual(self.launched(*words).code, 0, words)

    def approve_step(self, envelope_: dict) -> dict:  # type: ignore[type-arg]
        return next(s for s in envelope_["next"] if s["transition"] == "approve")

    def test_a_refused_run_hands_over_the_line_for_a_human(self) -> None:
        self.reach_proposed()
        result = self.launched("approve", "P-1")
        self.assertEqual(result.envelope["status"], "refused")
        step = self.approve_step(result.envelope)
        self.assertEqual((step["needs"], step["hand_off"]), ("human", self.hand_off()))

    def test_status_carries_the_hand_off_in_its_data_and_the_same_text(self) -> None:
        self.reach_proposed()
        result = self.launched("status")
        (entry,) = result.envelope["data"]["subjects"]
        self.assertEqual(self.approve_step(entry)["hand_off"], self.hand_off())
        self.assertEqual(
            result.envelope["text"], "P-1: proposed; allowed: nothing; needs a human: approve P-1"
        )

    def test_a_step_a_human_may_take_has_no_hand_off(self) -> None:
        self.reach_proposed()
        step = self.approve_step(self.launched("status", actor=HUMAN).envelope["data"]["subjects"][0])
        self.assertTrue(step["allowed"])
        self.assertNotIn("hand_off", step)
        self.assertNotIn("needs", step)

    def test_an_injected_runtime_gives_no_hand_off(self) -> None:
        for words in (("new", "P-1"), ("propose", "P-1")):
            self.cli(*words)
        refused = self.approve_step(self.cli("approve", "P-1").envelope)
        self.assertEqual(refused["needs"], "human")
        self.assertNotIn("hand_off", refused)
        (entry,) = self.cli("status").envelope["data"]["subjects"]
        self.assertNotIn("hand_off", self.approve_step(entry))

    def test_an_argv0_that_is_not_a_file_gives_no_hand_off(self) -> None:
        self.assertEqual(self.launched("init", script=False).code, 0)
        for words in (("new", "P-1"), ("propose", "P-1")):
            self.assertEqual(self.launched(*words, script=False).code, 0)
        step = self.approve_step(self.launched("approve", "P-1", script=False).envelope)
        self.assertEqual(step["needs"], "human")
        self.assertNotIn("hand_off", step)


if __name__ == "__main__":
    unittest.main()
