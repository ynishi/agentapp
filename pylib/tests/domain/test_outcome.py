import unittest

from agentapp.domain.actor import ActorKind
from agentapp.domain.outcome import ErrorInfo, NextStep, Outcome, Status, exit_code
from agentapp.domain.refusal import RefusalReason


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


class ErrorInfoTest(unittest.TestCase):
    def test_r8_refused_error_carries_default_dont_entries(self) -> None:
        error = ErrorInfo.refused("approve", "needs human", "ask a human")
        self.assertIn("do not write the ledger directly", error.dont)
        self.assertIn("do not claim a different actor", error.dont)
        self.assertEqual(error.to_dict()["dont"], list(error.dont))


class NextStepTest(unittest.TestCase):
    def step(self, reason: RefusalReason | None) -> NextStep:
        return NextStep("approve", "P-1", (ActorKind.HUMAN,), "proposed -> approved", reason)

    def test_a_step_with_no_reason_is_allowed_and_needs_no_human(self) -> None:
        step = self.step(None)
        self.assertEqual((step.allowed, step.needs_human), (True, False))

    def test_a_step_refused_for_a_human_needs_one(self) -> None:
        step = self.step(RefusalReason.NEEDS_HUMAN)
        self.assertEqual((step.allowed, step.needs_human), (False, True))

    def test_a_step_refused_for_any_other_reason_does_not_say_it_needs_a_human(self) -> None:
        others = [r for r in RefusalReason if r.name != "NEEDS_HUMAN"]
        self.assertEqual(len(others), len(RefusalReason) - 1)
        for reason in others:
            with self.subTest(reason=reason):
                step = self.step(reason)
                self.assertEqual((step.allowed, step.needs_human), (False, False))


if __name__ == "__main__":
    unittest.main()
