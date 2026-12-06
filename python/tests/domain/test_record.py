import dataclasses
import hashlib
import json
import unittest
from typing import Any

from agentapp.domain.outcome import Status
from agentapp.domain.plain import plain
from agentapp.domain.record import (
    GENESIS_PREV,
    AppChangedEntry,
    BrokenAt,
    CallEntry,
    FieldError,
    Fields,
    Record,
    RecordStored,
    Sound,
    TransitionRef,
    TransitionStored,
    TransitionStoredWithFields,
    Unapplied,
    app_version_of,
    applied,
    compute_hash,
    make_record,
    stored,
    stored_body,
    verify,
)
from tests.domain.samples import HAPPY, call, chain, invocation


class ChainTest(unittest.TestCase):
    def test_r4_intact_chain_verifies(self) -> None:
        self.assertEqual(verify(chain(*HAPPY)), Sound())
        self.assertEqual(verify([]), Sound())

    def test_r4_first_record_links_to_genesis(self) -> None:
        records = chain(*HAPPY)
        self.assertEqual(records[0].prev, GENESIS_PREV)
        self.assertEqual(records[1].prev, records[0].hash)

    def test_r4_altered_record_is_found_at_its_seq(self) -> None:
        records = chain(*HAPPY)
        entry = records[1].entry
        assert isinstance(entry, CallEntry)
        evil = dataclasses.replace(
            records[1],
            entry=dataclasses.replace(entry, invocation=dataclasses.replace(entry.invocation, actor="x")),
        )
        self.assertEqual(verify([records[0], evil, records[2]]), BrokenAt(2))

    def test_r4_altered_last_record_is_found(self) -> None:
        records = chain(*HAPPY)
        evil = dataclasses.replace(
            records[2], entry=dataclasses.replace(records[2].entry, effect=Unapplied(Status.FAILED))
        )
        self.assertEqual(verify(records[:2] + [evil]), BrokenAt(3))

    def test_r4_removed_record_breaks_the_chain(self) -> None:
        records = chain(*HAPPY)
        self.assertEqual(verify([records[0], records[2]]), BrokenAt(2))

    def test_r4_first_record_must_use_genesis(self) -> None:
        self.assertEqual(verify(chain(*HAPPY)[1:]), BrokenAt(1))

    def test_hash_is_sha256_of_sorted_compact_json(self) -> None:
        record = chain(*HAPPY)[0]
        raw = json.dumps(record.body(), sort_keys=True, separators=(",", ":"))
        self.assertEqual(record.hash, hashlib.sha256(raw.encode()).hexdigest())
        self.assertEqual(record.hash, compute_hash(record.body()))

    def test_record_round_trips_through_dict(self) -> None:
        for record in chain(*HAPPY):
            self.assertEqual(Record.from_dict(json.loads(json.dumps(record.to_dict()))),
                             record)


def sealed(ref: TransitionRef) -> Record:
    return make_record([], call(invocation("new"), Status.OK, ref))


CHANGED = AppChangedEntry("ai:bot", "2026-01-02T00:00:00Z", "v2", "v1")


class EntryTest(unittest.TestCase):
    """What each kind of entry is stored as, and which records applied a transition."""

    def test_an_app_changed_entry_is_stored_with_the_constants_of_its_kind(self) -> None:
        body = make_record(chain(*HAPPY), CHANGED).body()
        self.assertEqual(body["kind"], "app-changed")
        self.assertEqual(
            body["invocation"],
            {"actor": "ai:bot", "command": "app-changed", "args": [],
             "time": "2026-01-02T00:00:00Z", "app_version": "v2", "previous_version": "v1"},
        )
        self.assertEqual((body["status"], body["transition"]), ("ok", None))

    def test_a_call_is_stored_with_a_null_previous_version_and_its_status(self) -> None:
        (record,) = chain(("approve", "proposed", "approved", Status.REFUSED))
        body = record.body()
        self.assertEqual((body["kind"], body["status"], body["transition"]), ("call", "refused", None))
        self.assertIsNone(body["invocation"]["previous_version"])

    def test_every_kind_of_entry_reads_back_as_it_was(self) -> None:
        records = chain(*HAPPY, ("start", "approved", "doing", Status.FAILED))
        records.append(make_record(records, CHANGED))
        for record in records:
            self.assertEqual(Record.from_dict(json.loads(json.dumps(record.to_dict()))), record)
        self.assertEqual(verify(records), Sound())

    def test_applied_gives_only_the_records_that_applied_a_transition(self) -> None:
        records = chain(*HAPPY[:2], ("approve", "proposed", "approved", Status.REFUSED))
        records.append(make_record(records, CHANGED))
        records.append(make_record(records, call(invocation("hello"), Status.OK)))
        steps = applied(records)
        self.assertEqual([s.record.seq for s in steps], [1, 2])
        self.assertEqual([s.ref.transition for s in steps], ["new", "propose"])
        self.assertEqual([s.invocation.command for s in steps], ["new", "propose"])
        self.assertEqual(applied(iter(records)), steps)

    def test_the_app_version_of_a_record_is_the_version_it_was_made_under(self) -> None:
        records = chain(*HAPPY[:1])
        records.append(make_record(records, CHANGED))
        self.assertEqual([app_version_of(r) for r in records], ["v1", "v2"])


def line_of(record: Record, **changes: Any) -> dict[str, Any]:
    """The stored line of ``record`` with ``changes`` made to it (``invocation__x`` for a key inside)."""
    raw = json.loads(json.dumps(record.to_dict()))
    for key, value in changes.items():
        if key.startswith("invocation__"):
            raw["invocation"][key[len("invocation__"):]] = value
        else:
            raw[key] = value
    return raw


class StrictReadTest(unittest.TestCase):
    """A line whose values no record has is not read, whatever its hash says."""

    def test_a_line_of_a_pair_no_record_has_is_refused(self) -> None:
        call_record = chain(*HAPPY[:1])[0]
        changed = make_record([], CHANGED)
        ref = call_record.to_dict()["transition"]
        for label, raw in (
            ("a call with a previous version", line_of(call_record, invocation__previous_version="v0")),
            ("a refused call naming a transition", line_of(call_record, status="refused")),
            ("an app change with a transition", line_of(changed, transition=ref)),
            ("an app change under another command", line_of(changed, invocation__command="new")),
            ("an app change with arguments", line_of(changed, invocation__args=["x"])),
            ("an app change that is not ok", line_of(changed, status="failed")),
            ("an app change without a previous version", line_of(changed, invocation__previous_version=None)),
            ("an app change with a previous version that is not text", line_of(changed, invocation__previous_version=1)),
            ("a kind no record has", line_of(call_record, kind="note")),
        ):
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    Record.from_dict(raw)

    def test_an_app_change_line_without_a_previous_version_key_is_refused(self) -> None:
        raw = line_of(make_record([], CHANGED))
        del raw["invocation"]["previous_version"]
        with self.assertRaises(ValueError):
            Record.from_dict(raw)

    def test_a_call_line_without_a_previous_version_key_reads_as_null(self) -> None:
        record = chain(*HAPPY[:1])[0]
        raw = line_of(record)
        del raw["invocation"]["previous_version"]
        self.assertEqual(Record.from_dict(raw), record)


class FieldsTest(unittest.TestCase):
    def test_a_record_without_fields_has_no_fields_key_and_keeps_its_old_hash(self) -> None:
        record = sealed(TransitionRef("P-1", "new", None, "draft"))
        body = {
            "seq": 1,
            "prev": GENESIS_PREV,
            "kind": "call",
            "invocation": {
                "actor": "ai:bot", "command": "new", "args": ["P-1"],
                "time": "2026-01-01T00:00:00Z", "app_version": "v1",
                "previous_version": None,
            },
            "status": "ok",
            "transition": {"subject": "P-1", "transition": "new", "from": None, "to": "draft"},
        }
        self.assertEqual(record.body(), body)
        self.assertNotIn("fields", record.to_dict()["transition"])
        self.assertEqual(record.hash, compute_hash(body))
        self.assertEqual(
            record.hash, "f938608f092056ab4ef1379482806e7fbbc39f0b1aa6fc8d7bbc4ea8f2cf53bc"
        )

    def test_fields_are_written_sorted_and_read_back(self) -> None:
        fields = Fields.of({"title": "t", "check": "c"})
        record = sealed(TransitionRef("V-1", "propose", None, "proposed", fields))
        written = record.to_dict()["transition"]["fields"]
        self.assertEqual(list(written), ["check", "title"])
        again = Record.from_dict(json.loads(json.dumps(record.to_dict())))
        self.assertEqual(again, record)
        (step,) = applied([again])
        self.assertEqual(step.ref.fields.as_dict(), {"check": "c", "title": "t"})
        self.assertEqual(verify([again]), Sound())

    def test_fields_change_the_hash(self) -> None:
        bare = sealed(TransitionRef("V-1", "propose", None, "proposed"))
        kept = sealed(TransitionRef("V-1", "propose", None, "proposed", Fields.of({"a": 1})))
        self.assertNotEqual(bare.hash, kept.hash)

    def test_fields_hold_scalars_in_name_order_and_can_be_hashed_and_dumped(self) -> None:
        fields = Fields.of({"b": 1.5, "a": "x", "c": True, "d": 2})
        self.assertEqual(fields.pairs, (("a", "x"), ("b", 1.5), ("c", True), ("d", 2)))
        self.assertEqual(hash(fields), hash(Fields.of({"d": 2, "c": True, "a": "x", "b": 1.5})))
        self.assertEqual(json.loads(json.dumps(fields.as_dict())), fields.as_dict())
        self.assertEqual((fields.get("a"), fields.get("zz"), fields.get("zz", 0)), ("x", None, 0))
        self.assertEqual(Fields.of({}), Fields())

    def test_a_value_that_is_not_a_scalar_is_refused_naming_the_field(self) -> None:
        for bad in (None, [1], {"x": 1}, ("a",), b"x", object()):
            with self.assertRaises(FieldError) as caught:
                Fields.of({"ok": "fine", "tags": bad})
            self.assertEqual(caught.exception.name, "tags")

    def test_a_float_that_is_not_finite_is_refused(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(FieldError) as caught:
                Fields.of({"score": bad})
            self.assertEqual(caught.exception.name, "score")

    def test_a_name_that_is_not_a_string_and_a_non_mapping_are_refused(self) -> None:
        with self.assertRaises(FieldError):
            Fields.of({1: "x"})  # type: ignore[dict-item]
        with self.assertRaises(FieldError):
            Fields.of([("a", 1)])  # type: ignore[arg-type]

    def test_reading_a_record_applies_the_same_rule(self) -> None:
        raw = sealed(TransitionRef("V-1", "propose", None, "proposed")).to_dict()
        raw["transition"]["fields"] = {"tags": ["a"]}
        with self.assertRaises(FieldError):
            Record.from_dict(raw)
        raw["transition"]["fields"] = "not a mapping"
        with self.assertRaises(FieldError):
            Record.from_dict(raw)


class StoredFormTest(unittest.TestCase):
    def test_a_transition_with_fields_and_one_without_are_different_types(self) -> None:
        bare = stored_body(sealed(TransitionRef("P-1", "new", None, "draft"))).transition
        kept = stored_body(sealed(
            TransitionRef("V-1", "propose", None, "proposed", Fields.of({"a": 1}))
        )).transition
        self.assertIs(type(bare), TransitionStored)
        self.assertEqual(kept, TransitionStoredWithFields("V-1", "propose", None, "proposed", {"a": 1}))
        # Not a subclass, so ``case TransitionStored()`` does not take a transition with fields.
        self.assertNotIsInstance(kept, TransitionStored)

    def test_the_stored_record_is_the_body_and_the_hash(self) -> None:
        record = chain(*HAPPY)[1]
        self.assertIsInstance(stored(record), RecordStored)
        self.assertEqual(plain(stored(record)), {**plain(stored_body(record)), "hash": record.hash})
        self.assertEqual(record.to_dict(), plain(stored(record)))
        self.assertEqual(record.body(), plain(stored_body(record)))
        self.assertEqual(plain(stored_body(record))["invocation"]["args"], ["P-1"])


if __name__ == "__main__":
    unittest.main()
