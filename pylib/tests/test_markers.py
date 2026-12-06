"""V-6: the framework's own features are reached only through for_ai and self.ai."""

import unittest

from agentapp.domain.actor import DEFAULT_ACTOR
from agentapp.domain.machine import AtSubject, Machine, NoSubject
from agentapp.management.base import AiContext, Marked, Unmarked, marker_of
from agentapp.management.registry import discover, return_acceptable, return_problem
from tests.management.apps import AppTestCase

UNMARKED = (
    "from agentapp.management.base import BaseCommand\n"
    "class Command(BaseCommand):\n"
    "    def handle(self, *args, **options):\n"
    "        return {'a': 1}\n"
)
MARKED = (
    "from agentapp.management.base import BaseCommand, for_ai\n"
    "@for_ai\n"
    "class Command(BaseCommand):\n"
    "    def handle(self, *args, **options):\n"
    "        return {'a': 1}\n"
)


class MarkerTest(AppTestCase):
    def test_unmarked_command_returning_a_dict_is_rejected_with_a_fix_naming_for_ai(self) -> None:
        self.add_command("plain", UNMARKED)
        spec = discover(self.package, self.commands_dir, Machine((), ())).specs["plain"]
        self.assertEqual(spec.role, Unmarked())
        self.assertFalse(return_acceptable(spec, {"a": 1}))
        why, fix = return_problem(spec, {"a": 1})
        self.assertIn("for_ai", fix)

    def test_marked_command_may_return_a_dict(self) -> None:
        self.add_command("marked", MARKED)
        spec = discover(self.package, self.commands_dir, Machine((), ())).specs["marked"]
        self.assertEqual(spec.role, Marked())
        self.assertTrue(return_acceptable(spec, {"a": 1}))

    def test_only_for_ai_marks_a_command(self) -> None:
        self.add_command("plain", UNMARKED)
        self.add_command("marked", MARKED)
        from agentapp.management.registry import load_command_class

        self.assertEqual(marker_of(load_command_class(self.package, "plain")), Unmarked())
        self.assertEqual(marker_of(load_command_class(self.package, "marked")), Marked())

    def test_self_ai_exposes_actor_state_and_records(self) -> None:
        self.add_command("marked", MARKED)
        from agentapp.management.registry import load_command_class

        command = load_command_class(self.package, "marked")()
        command.attach_ai(AiContext(DEFAULT_ACTOR, AtSubject("P-1", "draft"), ()))
        self.assertEqual(
            (command.ai.actor, command.ai.state, command.ai.records),
            (DEFAULT_ACTOR, "draft", ()),
        )

    def test_self_ai_subject_is_the_id_the_run_acts_on_and_an_error_without_one(self) -> None:
        self.add_command("marked", MARKED)
        from agentapp.management.registry import load_command_class

        command = load_command_class(self.package, "marked")()
        command.attach_ai(AiContext(DEFAULT_ACTOR, AtSubject("P-1", "draft"), ()))
        self.assertEqual(command.ai.subject, "P-1")
        command.attach_ai(AiContext(DEFAULT_ACTOR, NoSubject(), ()))
        with self.assertRaises(RuntimeError):
            command.ai.subject


if __name__ == "__main__":
    unittest.main()
