import json
import unittest

from agentapp.domain.actor import ActorKind
from agentapp.domain.outcome import (
    ErrorInfo,
    NextStep,
    Outcome,
    StateChange,
    Status,
    exit_code,
    to_json,
)


def outcome(status: Status, **kwargs: object) -> Outcome:
    return Outcome(status, "approve", "human:alice", **kwargs)  # type: ignore[arg-type]


class ExitCodeTest(unittest.TestCase):
    def test_r8_exit_codes_follow_status(self) -> None:
        self.assertEqual(exit_code(outcome(Status.OK)), 0)
        self.assertEqual(exit_code(outcome(Status.REFUSED)), 1)
        self.assertEqual(exit_code(outcome(Status.FAILED)), 1)
        self.assertEqual(exit_code(outcome(Status.UNUSABLE)), 2)

    def test_r8_failed_uses_given_returncode(self) -> None:
        self.assertEqual(exit_code(outcome(Status.FAILED, returncode=7)), 7)
        self.assertEqual(exit_code(outcome(Status.FAILED, returncode=0)), 1)  # never reads as ok


class EnvelopeTest(unittest.TestCase):
    def test_r9_to_json_is_one_sorted_deterministic_object(self) -> None:
        out = outcome(
            Status.OK,
            data={"plan": "P-1", "a": 1},
            state=StateChange("P-1", "proposed", "approved"),
            next=(NextStep("start P-1", "start", (ActorKind.AI, ActorKind.HUMAN),
                           True, "approved -> doing"),),
            record=12,
        )
        text = to_json(out)
        self.assertEqual(text, to_json(out))
        self.assertNotIn("\n", text)
        parsed = json.loads(text)
        self.assertEqual(list(parsed), sorted(parsed))
        self.assertEqual(parsed["state"], {"from": "proposed", "subject": "P-1",
                                           "to": "approved"})
        self.assertEqual(parsed["next"][0]["actor"], "any")
        self.assertIsNone(parsed["error"])
        self.assertEqual(parsed["record"], 12)

    def test_r8_refused_error_carries_default_dont_entries(self) -> None:
        error = ErrorInfo.refused("approve", "needs human", "ask a human")
        self.assertIn("do not write the ledger directly", error.dont)
        self.assertIn("do not claim a different actor", error.dont)
        parsed = json.loads(to_json(outcome(Status.REFUSED, error=error)))
        self.assertEqual(parsed["error"]["dont"], list(error.dont))
        self.assertEqual(parsed["status"], "refused")

    def test_blocked_next_step_names_who_is_needed(self) -> None:
        step = NextStep("approve P-1", "approve", (ActorKind.HUMAN,), False,
                        "proposed -> approved", needs="human")
        self.assertEqual(step.to_dict()["actor"], "human")
        self.assertEqual(step.to_dict()["needs"], "human")


if __name__ == "__main__":
    unittest.main()
