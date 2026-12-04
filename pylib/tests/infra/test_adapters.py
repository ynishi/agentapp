import tempfile
import unittest
from pathlib import Path

from agentapp.app.ports import LedgerMissing
from agentapp.domain.actor import DEFAULT_ACTOR, Actor, ActorKind
from agentapp.domain.outcome import Status
from agentapp.domain.record import RecordKind, make_record
from agentapp.infra.actor_env import EnvActor
from agentapp.infra.clock import SystemClock
from agentapp.infra.ledger_file import FileLedger
from agentapp.infra.runtime import default_runtime, ledger_path
from agentapp.infra.source_hash import DirectoryHasher
from agentapp.testing import MemoryLedger, make_test_runtime
from tests.domain.samples import HUMAN, invocation


class ActorEnvTest(unittest.TestCase):
    def test_absent_gives_default(self) -> None:
        self.assertEqual(EnvActor({}).actor(), DEFAULT_ACTOR)

    def test_parses_human_and_ai(self) -> None:
        env = {"AGENTAPP_ACTOR": "human:alice"}
        self.assertEqual(EnvActor(env).actor(), Actor(ActorKind.HUMAN, "alice"))
        env = {"AGENTAPP_ACTOR": "ai:bot"}
        self.assertEqual(EnvActor(env).actor(), Actor(ActorKind.AI, "bot"))

    def test_malformed_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            EnvActor({"AGENTAPP_ACTOR": "robot:x"}).actor()


class ClockTest(unittest.TestCase):
    def test_utc_iso_8601(self) -> None:
        self.assertRegex(SystemClock().now(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class HasherTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "sub").mkdir()
        (self.root / "a.py").write_text("x = 1\n")
        (self.root / "sub" / "b.py").write_text("y = 2\n")
        self.hasher = DirectoryHasher((("app", self.root),))

    def test_stable_and_hex(self) -> None:
        first = self.hasher.app_version()
        self.assertEqual(first, self.hasher.app_version())
        self.assertRegex(first, r"^[0-9a-f]{64}$")

    def test_changes_when_a_file_changes_or_is_added_or_renamed(self) -> None:
        before = self.hasher.app_version()
        (self.root / "a.py").write_text("x = 2\n")
        changed = self.hasher.app_version()
        self.assertNotEqual(before, changed)
        (self.root / "c.py").write_text("")
        added = self.hasher.app_version()
        self.assertNotEqual(changed, added)
        (self.root / "c.py").rename(self.root / "d.py")
        self.assertNotEqual(added, self.hasher.app_version())

    def test_ignores_pycache_and_non_python(self) -> None:
        before = self.hasher.app_version()
        (self.root / "__pycache__").mkdir()
        (self.root / "__pycache__" / "a.py").write_text("junk")
        (self.root / "notes.txt").write_text("junk")
        self.assertEqual(before, self.hasher.app_version())

    def test_label_is_part_of_the_hash(self) -> None:
        other = DirectoryHasher((("framework", self.root),))
        self.assertNotEqual(self.hasher.app_version(), other.app_version())


class RuntimeTest(unittest.TestCase):
    def test_default_runtime_paths_and_ports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = default_runtime(root, "plan", environ={"AGENTAPP_ACTOR": "human:a"})
            self.assertEqual(ledger_path(root, "plan"), root / ".agentapp/plan/ledger.jsonl")
            self.assertFalse(runtime.ledger.exists())
            self.assertEqual(runtime.actors.actor().kind, ActorKind.HUMAN)
            self.assertRegex(runtime.hasher.app_version(), r"^[0-9a-f]{64}$")
            self.assertTrue(runtime.clock.now().endswith("Z"))


class TestingRuntimeTest(unittest.TestCase):
    def test_same_port_shape_as_the_file_ledger(self) -> None:
        runtime = make_test_runtime(actor=HUMAN, version="v9", time="T")
        self.assertEqual(runtime.actors.actor(), HUMAN)
        self.assertEqual((runtime.clock.now(), runtime.hasher.app_version()), ("T", "v9"))
        with runtime.ledger.transact() as tx:
            self.assertEqual(tx.records(), [])
            tx.append(make_record(tx.records(), RecordKind.CALL, invocation(), Status.OK))
        with runtime.ledger.transact() as tx:
            self.assertEqual([r.seq for r in tx.records()], [1])

    def test_missing_memory_ledger(self) -> None:
        ledger = MemoryLedger(present=False)
        self.assertFalse(ledger.exists())
        with self.assertRaises(LedgerMissing):
            with ledger.transact():
                pass
        ledger.create()
        self.assertTrue(ledger.exists())

    def test_runtime_is_interchangeable_with_the_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real = default_runtime(Path(tmp), "plan")
            fake = make_test_runtime()
        self.assertEqual(
            {f for f in vars(real)}, {f for f in vars(fake)},
        )
        self.assertIsInstance(real.ledger, FileLedger)
