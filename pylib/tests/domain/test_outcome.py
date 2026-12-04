import unittest

from agentapp.domain.actor import ActorKind
from agentapp.domain.outcome import ErrorInfo, NextStep, Outcome, Status, exit_code
from agentapp.domain.refusal import Allowed, NeedsHuman, NotForActor, StepVerdict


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
    def step(self, verdict: StepVerdict | None = None) -> NextStep:
        actors = (ActorKind.HUMAN,)
        if verdict is None:
            return NextStep("approve", "P-1", actors, "proposed -> approved")
        return NextStep("approve", "P-1", actors, "proposed -> approved", verdict)

    def test_a_step_is_allowed_unless_it_says_otherwise(self) -> None:
        self.assertEqual(self.step().verdict, Allowed())

    def test_a_step_carries_the_verdict_it_was_given_with_its_message(self) -> None:
        for verdict in (NeedsHuman("a person decides"), NotForActor("for another actor")):
            with self.subTest(verdict=verdict):
                self.assertEqual(self.step(verdict).verdict, verdict)


if __name__ == "__main__":
    unittest.main()
