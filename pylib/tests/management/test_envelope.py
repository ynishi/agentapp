"""The envelope: what a run prints, and the form of each next step in it."""

import json
import shlex
import unittest
from pathlib import Path

from agentapp.domain.actor import ActorKind
from agentapp.domain.outcome import ErrorInfo, NextStep, Outcome, StateChange, Status
from agentapp.domain.refusal import RefusalReason
from agentapp.infra.actor_env import ENV_VAR
from agentapp.management.contract import (
    HumanOnly,
    Launch,
    Literal,
    NoCommand,
    NoLaunch,
    Open,
    PersonLine,
    Slot,
    SubjectWord,
)
from agentapp.management.envelope import dumps, envelope, step_view, step_wire, to_wire
from agentapp.management.registry import ArgumentSpec, CommandSpec
from tests.runapps import HUMAN, RunAppCase

LAUNCH = Launch(Path("/work/app/manage.py"), Path("/work/app"))

APPROVE = CommandSpec(
    "approve", "", (
        ArgumentSpec("plan_id", (), True, "the plan", True, None),
        ArgumentSpec("reason", ("--reason",), True, "why", True, None),
        ArgumentSpec("mode", ("--mode",), False, "how", True, ("fast", "slow")),
        ArgumentSpec("force", ("--force",), False, "skip checks", False, None),
    ), True, "approve", "plan_id",
)
SPECS = {"approve": APPROVE}

BOTH = (ActorKind.AI, ActorKind.HUMAN)
HUMAN_ONLY = (ActorKind.HUMAN,)


def step(
    reason: RefusalReason | None = None, subject: str | None = "P-1",
    actors: tuple[ActorKind, ...] = HUMAN_ONLY,
) -> NextStep:
    return NextStep("approve", subject, actors, "proposed -> approved", reason)


class StepWireTest(unittest.TestCase):
    def wire(self, next_step: NextStep, launch: Launch | None = LAUNCH) -> dict:  # type: ignore[type-arg]
        return step_wire(step_view(next_step, SPECS, launch))

    def test_a_step_keeps_the_keys_it_always_had_and_adds_argv_and_params(self) -> None:
        wire = self.wire(step(None))
        self.assertEqual(
            set(wire), {"command", "transition", "actor", "allowed", "effect", "argv", "params"}
        )
        self.assertEqual(
            (wire["command"], wire["transition"], wire["actor"], wire["allowed"], wire["effect"]),
            ("approve P-1", "approve", "human", True, "proposed -> approved"),
        )

    def test_argv_is_the_name_and_the_words_with_a_slot_as_an_object(self) -> None:
        self.assertEqual(
            self.wire(step(None))["argv"],
            ["approve", "P-1", "--reason", {"slot": "reason"}],
        )
        self.assertEqual(
            self.wire(step(None, subject=None))["argv"],
            ["approve", {"slot": "plan_id"}, "--reason", {"slot": "reason"}],
        )

    def test_params_are_positional_or_option_with_their_keys(self) -> None:
        positional, reason, mode, force = self.wire(step(None))["params"]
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
        refusals = {
            "allowed": None,
            "state differs": RefusalReason.STATE_DIFFERS,
            "unknown": RefusalReason.UNKNOWN_TRANSITION,
            "actor kind": RefusalReason.ACTOR_KIND,
        }
        for label, reason in refusals.items():
            with self.subTest(reason=label):
                wire = self.wire(step(reason))
                self.assertNotIn("needs", wire)
                self.assertNotIn("hand_off", wire)
        wire = self.wire(step(RefusalReason.NEEDS_HUMAN))
        self.assertEqual((wire["needs"], wire["allowed"]), ("human", False))
        self.assertEqual(
            wire["hand_off"],
            f"cd /work/app && {ENV_VAR}=human:<name> python3 -I /work/app/manage.py "
            "approve P-1 --reason <reason>",
        )

    def test_without_a_launch_there_is_no_hand_off_but_still_needs(self) -> None:
        wire = self.wire(step(RefusalReason.NEEDS_HUMAN), launch=None)
        self.assertEqual(wire["needs"], "human")
        self.assertNotIn("hand_off", wire)

    def test_actor_is_the_one_kind_or_any(self) -> None:
        self.assertEqual(self.wire(step(None, actors=HUMAN_ONLY))["actor"], "human")
        self.assertEqual(self.wire(step(None, actors=(ActorKind.AI,)))["actor"], "ai")
        self.assertEqual(self.wire(step(None, actors=BOTH))["actor"], "any")

    def test_a_transition_with_no_command_is_named_with_no_words(self) -> None:
        view = step_view(NextStep("ghost", "P-1", BOTH, "a -> b"), SPECS, LAUNCH)
        self.assertEqual((view.command, view.argv, view.params), ("ghost", (Literal("ghost"),), ()))

    def test_a_human_step_no_command_takes_gets_no_hand_off_line(self) -> None:
        ghost = NextStep("ghost", "P-1", HUMAN_ONLY, "a -> b", RefusalReason.NEEDS_HUMAN)
        wire = step_wire(step_view(ghost, SPECS, LAUNCH))
        self.assertEqual(wire["needs"], "human")
        self.assertNotIn("hand_off", wire)

    def test_the_view_holds_typed_words(self) -> None:
        view = step_view(step(None, subject="P-1"), SPECS, LAUNCH)
        self.assertEqual(
            view.argv, (Literal("approve"), SubjectWord("P-1"), Literal("--reason"), Slot("reason"))
        )
        self.assertEqual((view.allowed, view.needs_human), (True, False))

    def test_a_human_actors_own_step_has_no_hand_off_on_the_wire_though_the_view_has_the_line(
        self,
    ) -> None:
        view = step_view(step(None), SPECS, LAUNCH)
        self.assertIsInstance(view.who, HumanOnly)
        self.assertIsInstance(view.who.hand_off, PersonLine)  # type: ignore[union-attr]
        wire = step_wire(view)
        self.assertNotIn("hand_off", wire)
        self.assertNotIn("needs", wire)

    def test_an_ai_actors_human_only_step_has_the_line(self) -> None:
        view = step_view(step(RefusalReason.NEEDS_HUMAN), SPECS, LAUNCH)
        self.assertEqual(
            view.who,
            HumanOnly(PersonLine(
                f"cd /work/app && {ENV_VAR}=human:<name> python3 -I /work/app/manage.py "
                "approve P-1 --reason <reason>"
            )),
        )
        self.assertEqual(step_wire(view)["hand_off"], view.who.hand_off.text)  # type: ignore[union-attr]

    def test_who_says_why_there_is_no_line(self) -> None:
        needs = RefusalReason.NEEDS_HUMAN
        ghost = NextStep("ghost", "P-1", HUMAN_ONLY, "a -> b", needs)
        self.assertEqual(step_view(ghost, SPECS, LAUNCH).who, HumanOnly(NoCommand()))
        self.assertEqual(step_view(step(needs), SPECS, None).who, HumanOnly(NoLaunch()))
        self.assertEqual(step_view(step(None, actors=BOTH), SPECS, LAUNCH).who, Open(frozenset(BOTH)))


class EnvelopeTest(unittest.TestCase):
    def outcome(self) -> Outcome:
        return Outcome(
            Status.REFUSED, "approve", "ai:bot", "text", {"b": 1, "a": 2},
            StateChange("P-1", "proposed", "approved"),
            (step(RefusalReason.NEEDS_HUMAN), step(None, actors=BOTH)),
            ErrorInfo.refused("what", "why", "fix"), 12,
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
        self.assertEqual(parsed["record"], 12)
        self.assertEqual(parsed["error"]["dont"], list(ErrorInfo.refused("", "", "").dont))

    def test_a_bare_outcome_has_null_state_and_error_and_no_steps(self) -> None:
        wire = to_wire(envelope(Outcome(Status.OK, "c", "ai:bot"), {}, None))
        self.assertEqual(
            wire,
            {"status": "ok", "command": "c", "actor": "ai:bot", "text": "", "data": {},
             "state": None, "next": [], "error": None, "record": None},
        )

    def test_non_ascii_text_is_kept_and_nan_is_refused(self) -> None:
        text = dumps(envelope(Outcome(Status.OK, "c", "ai:bot", text="é"), {}, None))
        self.assertIn("é", text)
        bad = Outcome(Status.OK, "c", "ai:bot", data={"x": float("nan")})
        with self.assertRaises(ValueError):
            dumps(envelope(bad, {}, None))

    def test_the_envelope_holds_the_views_of_the_steps(self) -> None:
        env = envelope(self.outcome(), SPECS, LAUNCH)
        self.assertEqual([v.needs_human for v in env.next], [True, False])
        self.assertEqual(env.next[0], step_view(step(RefusalReason.NEEDS_HUMAN), SPECS, LAUNCH))


class LaunchedRunTest(RunAppCase):
    """Where the hand-off line comes from: how the run was started."""

    def hand_off(self) -> str:
        return (
            f"cd {shlex.quote(str(self.project.resolve()))} && {ENV_VAR}=human:<name> "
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
