import unittest

from agentapp.domain.actor import DEFAULT_ACTOR, Actor, ActorKind, actor_text, parse_actor


class ActorTest(unittest.TestCase):
    def test_r13_default_actor_is_ai(self) -> None:
        self.assertIs(DEFAULT_ACTOR.kind, ActorKind.AI)
        self.assertEqual(parse_actor(None), DEFAULT_ACTOR)
        self.assertEqual(parse_actor("  "), DEFAULT_ACTOR)

    def test_r13_human_only_when_stated(self) -> None:
        self.assertEqual(parse_actor("human:alice"), Actor(ActorKind.HUMAN, "alice"))
        self.assertEqual(parse_actor("ai:bot"), Actor(ActorKind.AI, "bot"))

    def test_r13_malformed_value_is_an_error_not_a_default(self) -> None:
        for bad in ("alice", "robot:x", "human:", ":x"):
            with self.assertRaises(ValueError):
                parse_actor(bad)

    def test_actor_renders_as_it_parses(self) -> None:
        self.assertEqual(str(parse_actor("human:alice")), "human:alice")

    def test_actor_text_is_what_str_gives(self) -> None:
        for kind, name in ((ActorKind.HUMAN, "alice"), (ActorKind.AI, "bot")):
            self.assertEqual(actor_text(kind, name), str(Actor(kind, name)))
        self.assertEqual(actor_text(ActorKind.HUMAN, "alice"), "human:alice")
        self.assertEqual(actor_text(ActorKind.HUMAN, ""), "human:")


if __name__ == "__main__":
    unittest.main()
