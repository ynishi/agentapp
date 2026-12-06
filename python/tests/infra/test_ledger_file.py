import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from agentapp.app.ports import LedgerBroken, LedgerMissing
from agentapp.domain.outcome import Status
from agentapp.domain.record import (
    AppChangedEntry,
    Record,
    Sound,
    compute_hash,
    make_record,
    verify,
)
from agentapp.infra.ledger_file import FileLedger, encode_record, parse_ledger
from tests.domain.samples import call, chain, invocation

PYLIB = Path(__file__).resolve().parents[2]

WORKER = """
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from agentapp.domain.outcome import Status
from agentapp.domain.record import make_record
from agentapp.infra.ledger_file import FileLedger
from tests.domain.samples import call, invocation

ledger = FileLedger(Path(sys.argv[2]))
for _ in range(int(sys.argv[3])):
    with ledger.transact() as tx:
        tx.append(make_record(tx.records(), call(invocation(), Status.OK)))
"""


def add_one(ledger: FileLedger) -> Record:
    with ledger.transact() as tx:
        record = make_record(tx.records(), call(invocation(), Status.OK))
        tx.append(record)
    return record


def resealed(raw: dict[str, Any]) -> bytes:
    """A line holding ``raw`` with its hash made again, as one who rewrote the line would."""
    raw = {**raw, "hash": compute_hash({k: v for k, v in raw.items() if k != "hash"})}
    return (json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


class ImpossibleLineTest(unittest.TestCase):
    """A line whose values no record has is broken where it is, even with a fresh hash."""

    def test_each_impossible_line_is_broken_at_its_number(self) -> None:
        records = chain(("new", None, "draft", Status.OK))
        records.append(make_record(records, AppChangedEntry("ai:bot", "T", "v2", "v1")))
        head = b"".join(encode_record(r) for r in records)
        applied_line, changed_line = (r.to_dict() for r in records)
        transition = applied_line["transition"]
        for label, raw in (
            ("an app change with a transition", {**changed_line, "transition": transition}),
            ("an app change under another command",
             {**changed_line, "invocation": {**changed_line["invocation"], "command": "new"}}),
            ("an app change that is not ok", {**changed_line, "status": "failed"}),
            ("a call with a previous version",
             {**applied_line, "invocation": {**applied_line["invocation"], "previous_version": "v0"}}),
            ("a refused call naming a transition", {**applied_line, "status": "refused"}),
        ):
            with self.subTest(label):
                with self.assertRaises(LedgerBroken) as caught:
                    parse_ledger(head + resealed(raw))
                self.assertEqual(caught.exception.line, 3)
                self.assertIn("ValueError", caught.exception.reason)


class FileLedgerTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / ".agentapp" / "plan"
        self.ledger = FileLedger(self.dir / "ledger.jsonl")

    def test_missing_directory_is_not_an_empty_ledger(self) -> None:
        self.assertFalse(self.ledger.exists())
        with self.assertRaises(LedgerMissing):
            with self.ledger.transact():
                pass

    def test_created_ledger_is_empty(self) -> None:
        self.ledger.create()
        self.ledger.create()  # idempotent
        self.assertTrue(self.ledger.exists())
        with self.ledger.transact() as tx:
            self.assertEqual(tx.records(), [])

    def test_a_removed_ledger_file_is_missing_not_a_new_empty_ledger(self) -> None:
        self.ledger.create()
        add_one(self.ledger)
        self.ledger.path.unlink()
        self.assertFalse(self.ledger.exists())
        with self.assertRaises(LedgerMissing):
            with self.ledger.transact():
                pass
        self.assertFalse(self.ledger.path.exists())  # nothing was recreated

    def test_a_complete_last_line_without_its_newline_is_cut_short(self) -> None:
        self.ledger.create()
        add_one(self.ledger)
        add_one(self.ledger)
        self.ledger.path.write_bytes(self.ledger.path.read_bytes()[:-1])
        with self.ledger.transact() as tx:
            with self.assertRaises(LedgerBroken) as caught:
                tx.records()
        self.assertEqual(caught.exception.line, 2)

    def test_append_round_trips_and_one_line_per_record(self) -> None:
        self.ledger.create()
        first, second = add_one(self.ledger), add_one(self.ledger)
        with self.ledger.transact() as tx:
            self.assertEqual(tx.records(), [first, second])
        self.assertEqual(self.ledger.path.read_bytes().count(b"\n"), 2)

    def test_truncated_last_line_is_broken_and_kept(self) -> None:
        self.ledger.create()
        add_one(self.ledger)
        add_one(self.ledger)
        data = self.ledger.path.read_bytes()
        self.ledger.path.write_bytes(data[:-20])
        with self.ledger.transact() as tx:
            with self.assertRaises(LedgerBroken) as caught:
                tx.records()
        self.assertEqual(caught.exception.line, 2)
        self.assertEqual(self.ledger.path.read_bytes(), data[:-20])

    def test_garbage_and_non_record_lines_are_broken(self) -> None:
        self.ledger.create()
        add_one(self.ledger)
        for bad in (b"not json\n", b"[1]\n", b'{"seq": 2}\n', b"\n", b"\xff\n"):
            with self.subTest(bad=bad):
                good = self.ledger.path.read_bytes().split(b"\n")[0] + b"\n"
                self.ledger.path.write_bytes(good + bad)
                with self.ledger.transact() as tx:
                    with self.assertRaises(LedgerBroken) as caught:
                        tx.records()
                self.assertEqual(caught.exception.line, 2)

    def test_append_refuses_an_unterminated_tail(self) -> None:
        self.ledger.create()
        add_one(self.ledger)
        data = self.ledger.path.read_bytes()
        self.ledger.path.write_bytes(data[:-5])
        with self.assertRaises(LedgerBroken):
            add_one(self.ledger)
        self.assertEqual(self.ledger.path.read_bytes(), data[:-5])

    def test_two_processes_append_concurrently_and_chain_holds(self) -> None:
        self.ledger.create()
        args = [sys.executable, "-I", "-c", WORKER, str(PYLIB), str(self.ledger.path), "20"]
        procs = [subprocess.Popen(args, stderr=subprocess.PIPE) for _ in range(2)]
        for proc in procs:
            _, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, err.decode())
        with self.ledger.transact() as tx:
            records = tx.records()
        self.assertEqual([r.seq for r in records], list(range(1, 41)))
        self.assertEqual(verify(records), Sound())
