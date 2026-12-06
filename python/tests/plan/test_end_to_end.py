"""End to end: the sample app run as real subprocesses, from init to a verified ledger.

Also closes the open ends of V-5 (a documented-form command's output reaches the
envelope's ``text``) and V-6 (a marked command's dict reaches ``data``).
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

MANAGE = Path(__file__).resolve().parents[2] / "plan" / "manage.py"
AI = "ai:bot"
HUMAN = "human:alice"


class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def manage(self, actor: str, *args: str, code: int = 0) -> dict[str, Any]:
        env = {k: v for k, v in os.environ.items() if k != "AGENTAPP_ACTOR"}
        env["AGENTAPP_ACTOR"] = actor
        done = subprocess.run(
            [sys.executable, "-I", str(MANAGE), *args],
            cwd=self.root, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        envelope = json.loads(done.stdout)  # exactly one JSON object
        self.assertIsInstance(envelope, dict)
        self.assertEqual(done.stdout.count("\n"), 1)
        return envelope  # type: ignore[no-any-return]

    def allowed(self, envelope: dict[str, Any], transition: str) -> dict[str, Any]:
        return next(n for n in envelope["next"] if n["transition"] == transition)

    def test_the_whole_life_of_a_plan(self) -> None:
        self.assertEqual(self.manage(AI, "init")["status"], "ok")

        new = self.manage(AI, "new", "first plan")
        self.assertEqual(new["data"]["subject"], "P-1")  # V-6: the dict reaches data
        self.assertEqual(new["data"]["title"], "first plan")
        self.assertEqual(new["state"], {"subject": "P-1", "from": None, "to": "draft"})

        propose = self.manage(AI, "propose", "P-1")
        self.assertEqual(propose["state"]["to"], "proposed")
        approve_step = self.allowed(propose, "approve")
        self.assertFalse(approve_step["allowed"])
        self.assertEqual(approve_step["needs"], "human")

        refused = self.manage(AI, "approve", "P-1", "--reason", "looks fine", code=1)
        self.assertEqual(refused["status"], "refused")
        self.assertFalse(self.allowed(refused, "approve")["allowed"])
        self.assertEqual(self.allowed(refused, "approve")["needs"], "human")
        self.assertEqual(
            self.manage(AI, "status", "P-1")["data"]["subjects"][0]["state"], "proposed"
        )

        approved = self.manage(HUMAN, "approve", "P-1", "--reason", "looks fine")
        self.assertEqual(approved["state"]["to"], "approved")
        self.assertEqual(approved["data"]["reason"], "looks fine")
        self.assertEqual(self.manage(AI, "start", "P-1")["state"]["to"], "doing")
        self.assertEqual(self.manage(AI, "done", "P-1")["state"]["to"], "done")

        why = self.manage(AI, "audit", "why", "P-1")
        self.assertEqual(why["status"], "ok")
        text = json.dumps(why["data"])
        for name in ("new", "propose", "approve", "start", "done"):
            self.assertIn(f'"{name}"', text)
        self.assertIn(AI, text)
        self.assertIn(HUMAN, text)
        # The refused approve is recorded, but it is not a transition.
        self.assertEqual(text.count(HUMAN), 1)

        self.assertEqual(self.manage(AI, "audit", "verify")["status"], "ok")

    def test_hello_runs_unchanged_and_its_text_reaches_the_envelope(self) -> None:
        # V-5: a command in Django's documented form needs no change; init first.
        self.manage(AI, "init")
        hello = self.manage(AI, "hello", "there")
        self.assertEqual(hello["status"], "ok")
        self.assertEqual(hello["text"], "hello there\n")
        self.assertEqual(hello["data"], {})


if __name__ == "__main__":
    unittest.main()
