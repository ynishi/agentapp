import dataclasses
import hashlib
import json
import unittest

from agentapp.domain.outcome import Status
from agentapp.domain.record import GENESIS_PREV, Record, compute_hash, verify
from tests.domain.samples import HAPPY, chain


class ChainTest(unittest.TestCase):
    def test_r4_intact_chain_verifies(self) -> None:
        self.assertTrue(verify(chain(*HAPPY)).ok)
        self.assertTrue(verify([]).ok)

    def test_r4_first_record_links_to_genesis(self) -> None:
        records = chain(*HAPPY)
        self.assertEqual(records[0].prev, GENESIS_PREV)
        self.assertEqual(records[1].prev, records[0].hash)

    def test_r4_altered_record_is_found_at_its_seq(self) -> None:
        records = chain(*HAPPY)
        evil = dataclasses.replace(
            records[1], invocation=dataclasses.replace(records[1].invocation, actor="x")
        )
        result = verify([records[0], evil, records[2]])
        self.assertEqual((result.ok, result.broken_seq), (False, 2))

    def test_r4_altered_last_record_is_found(self) -> None:
        records = chain(*HAPPY)
        evil = dataclasses.replace(records[2], status=Status.FAILED)
        self.assertEqual(verify(records[:2] + [evil]).broken_seq, 3)

    def test_r4_removed_record_breaks_the_chain(self) -> None:
        records = chain(*HAPPY)
        self.assertEqual(verify([records[0], records[2]]).broken_seq, 2)

    def test_r4_first_record_must_use_genesis(self) -> None:
        self.assertEqual(verify(chain(*HAPPY)[1:]).broken_seq, 1)

    def test_hash_is_sha256_of_sorted_compact_json(self) -> None:
        record = chain(*HAPPY)[0]
        raw = json.dumps(record.body(), sort_keys=True, separators=(",", ":"))
        self.assertEqual(record.hash, hashlib.sha256(raw.encode()).hexdigest())
        self.assertEqual(record.hash, compute_hash(record.body()))

    def test_record_round_trips_through_dict(self) -> None:
        for record in chain(*HAPPY):
            self.assertEqual(Record.from_dict(json.loads(json.dumps(record.to_dict()))),
                             record)


if __name__ == "__main__":
    unittest.main()
