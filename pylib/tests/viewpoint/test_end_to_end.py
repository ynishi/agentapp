"""End to end: the viewpoint sample app run as real subprocesses, init to a verified ledger."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

MANAGE = Path(__file__).resolve().parents[2] / "viewpoint" / "manage.py"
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
        envelope = json.loads(done.stdout)
        self.assertIsInstance(envelope, dict)
        return envelope  # type: ignore[no-any-return]

    def test_the_whole_life_of_a_viewpoint(self) -> None:
        self.assertEqual(self.manage(AI, "init")["status"], "ok")

        proposed = self.manage(
            AI, "propose", "Errors documented", "--check", "every public function documents its errors"
        )
        self.assertEqual(proposed["data"]["subject"], "V-1")
        self.assertEqual(proposed["data"]["title"], "Errors documented")
        self.assertEqual(proposed["state"], {"subject": "V-1", "from": None, "to": "proposed"})

        refused = self.manage(AI, "adopt", "V-1", "--reason", "fine", code=1)
        self.assertEqual(refused["status"], "refused")
        step = next(n for n in refused["next"] if n["transition"] == "adopt")
        self.assertFalse(step["allowed"])
        self.assertEqual(step["needs"], "human")
        self.assertEqual(step["argv"], ["adopt", "V-1", "--reason", {"slot": "reason"}])
        self.assertEqual(
            step["hand_off"],
            f"cd {shlex.quote(os.path.realpath(self.root))} && AGENTAPP_ACTOR=human:\"<name>\" "
            f"python3 -I {shlex.quote(str(MANAGE))} adopt V-1 --reason \"<reason>\"",
        )

        adopted = self.manage(HUMAN, "adopt", "V-1", "--reason", "fine")
        self.assertEqual(adopted["state"]["to"], "active")
        self.assertEqual(adopted["data"], {"viewpoint": "V-1"})

        revised = self.manage(AI, "revise", "V-1", "--check", "public functions document raised errors")
        self.assertEqual(revised["state"]["to"], "revising")
        self.assertEqual(revised["data"]["check"], "public functions document raised errors")

        # The check in force stays in force while a revision waits for a human.
        checklist = self.manage(AI, "checklist")
        self.assertEqual(
            checklist["data"]["checks"],
            [{
                "id": "V-1", "title": "Errors documented",
                "check": "every public function documents its errors",
            }],
        )
        self.assertIn("- [ ] Errors documented: every public function", checklist["text"])
        self.assertEqual(self.manage(AI, "retire", "V-1", "--reason", "x", code=1)["status"], "refused")

        self.assertEqual(
            self.manage(HUMAN, "adopt", "V-1", "--reason", "revised text ok")["state"]["to"],
            "active",
        )
        self.assertEqual(
            self.manage(HUMAN, "retire", "V-1", "--reason", "no longer needed")["state"]["to"],
            "retired",
        )

        why = self.manage(AI, "audit", "why", "V-1")
        self.assertEqual(why["status"], "ok")
        text = json.dumps(why["data"])
        for name in ("propose", "adopt", "revise", "retire"):
            self.assertIn(f'"{name}"', text)
        self.assertIn(AI, text)
        self.assertIn(HUMAN, text)

        self.assertEqual(self.manage(AI, "audit", "verify")["status"], "ok")


if __name__ == "__main__":
    unittest.main()
