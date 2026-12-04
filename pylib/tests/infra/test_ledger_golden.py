"""Golden test: a ledger file written before the stored form was typed.

``tests/golden/ledger.jsonl`` was written once by the code of the time (the hand
built dicts of ``Record.to_dict``), from the ``STEPS`` below; it is not written
by hand and this module does not regenerate it. The records are hashed over
their stored form, so a ledger that exists today must stay readable and
verifiable after any change to how that form is made. The file holds records
with and without a transition, with and without fields (str, int, float and
bool), a ``from`` of null and of a state, a ``previous_version`` of null and of
a version (an app-changed record), refused and failed runs, and non-ASCII text.

For that file this module checks that:

- (a) it parses and its hash chain holds (what ``audit verify`` checks);
- (b) each record, written again from what was parsed, is the same bytes as its line;
- (c) each record's hash is the hash of its body;
- (d) the records built again from ``STEPS`` equal the parsed ones, line for line.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from agentapp.app import audit
from agentapp.domain.outcome import Status
from agentapp.domain.record import (
    Fields,
    Invocation,
    Record,
    RecordKind,
    TransitionRef,
    compute_hash,
    make_record,
)
from agentapp.infra.ledger_file import encode_record, parse_ledger

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "ledger.jsonl"

AI = "ai:bot"
HUMAN = "human:alice"

# (kind, invocation, status, transition), one per record, in order.
STEPS: tuple[tuple[RecordKind, Invocation, Status, TransitionRef | None], ...] = (
    (
        RecordKind.CALL,
        Invocation(AI, "new", ("P-1",), "2026-01-01T00:00:00Z", "v1"),
        Status.OK,
        TransitionRef("P-1", "new", None, "draft"),
    ),
    (
        RecordKind.CALL,
        Invocation(
            HUMAN, "propose", ("V-1", "--title", "Café ☕ 見る"), "2026-01-01T00:01:00Z", "v1"
        ),
        Status.OK,
        TransitionRef(
            "V-1", "propose", None, "proposed",
            Fields.of({
                "title": "Café ☕ 見る", "count": 3, "score": 0.1, "big": 1e20,
                "urgent": True, "archived": False,
            }),
        ),
    ),
    (
        RecordKind.CALL,
        Invocation(AI, "approve", ("P-1",), "2026-01-01T00:02:00Z", "v1"),
        Status.REFUSED,
        None,
    ),
    (
        RecordKind.APP_CHANGED,
        Invocation(AI, "app-changed", (), "2026-01-02T00:00:00Z", "v2", "v1"),
        Status.OK,
        None,
    ),
    (
        RecordKind.CALL,
        Invocation(AI, "propose", ("P-1",), "2026-01-02T00:00:00Z", "v2"),
        Status.OK,
        TransitionRef("P-1", "propose", "draft", "proposed"),
    ),
    (
        RecordKind.CALL,
        Invocation(HUMAN, "revise", ("V-1", "--title", "t2"), "2026-01-02T00:01:00Z", "v2"),
        Status.OK,
        TransitionRef("V-1", "revise", "proposed", "proposed", Fields.of({"title": "t2"})),
    ),
    (
        RecordKind.CALL,
        Invocation(AI, "start", ("P-1",), "2026-01-02T00:02:00Z", "v2"),
        Status.FAILED,
        None,
    ),
    (
        RecordKind.CALL,
        Invocation(AI, "status", (), "2026-01-02T00:03:00Z", "v2"),
        Status.UNUSABLE,
        None,
    ),
)


def build() -> list[Record]:
    """The records of ``STEPS``, each linked to the one before."""
    records: list[Record] = []
    for kind, invocation, status, transition in STEPS:
        records.append(make_record(records, kind, invocation, status, transition))
    return records


class LedgerGoldenTest(unittest.TestCase):
    def setUp(self) -> None:
        self.data = GOLDEN.read_bytes()
        self.lines = self.data.split(b"\n")[:-1]
        self.records = parse_ledger(self.data)

    def test_the_file_covers_what_the_stored_form_can_hold(self) -> None:
        raw = [json.loads(line) for line in self.lines]
        transitions = [r["transition"] for r in raw if r["transition"] is not None]
        self.assertEqual(len(raw), len(STEPS))
        self.assertTrue(any(r["transition"] is None for r in raw))
        self.assertTrue(any("fields" in t for t in transitions))
        self.assertTrue(any("fields" not in t for t in transitions))
        self.assertTrue(any(t["from"] is None for t in transitions))
        self.assertTrue(any(t["from"] is not None for t in transitions))
        versions = [r["invocation"]["previous_version"] for r in raw]
        self.assertIn(None, versions)
        self.assertIn("v1", versions)

    def test_a_the_chain_holds(self) -> None:
        result = audit.check_chain(self.records)
        self.assertEqual(result, audit.Verified(len(STEPS), self.records[-1].hash))

    def test_b_each_record_is_written_again_as_the_same_bytes(self) -> None:
        for line, record in zip(self.lines, self.records, strict=True):
            self.assertEqual(encode_record(record), line + b"\n")

    def test_c_each_hash_is_the_hash_of_the_body(self) -> None:
        for line, record in zip(self.lines, self.records, strict=True):
            stored = json.loads(line)["hash"]
            self.assertEqual(compute_hash(record.body()), stored)
            self.assertEqual(record.hash, stored)

    def test_d_the_records_built_again_are_the_parsed_ones(self) -> None:
        rebuilt = build()
        self.assertEqual(rebuilt, self.records)
        self.assertEqual(b"".join(encode_record(r) for r in rebuilt), self.data)


if __name__ == "__main__":
    unittest.main()
