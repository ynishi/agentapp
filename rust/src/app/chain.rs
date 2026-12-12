//! Chain: how records link to each other by hash (R4), and how a chain is checked.

use crate::domain::record::{Entry, Record};

/// The `prev` of the first record: 64 zeros.
pub const GENESIS_PREV: &str = "0000000000000000000000000000000000000000000000000000000000000000";

/// The port that hashes a record. The hash is defined over the record's stored
/// form, so the side that owns that form computes it.
pub trait RecordCodec {
    fn hash(&self, seq: u64, prev: &str, entry: &Entry) -> String;
}

/// Whether a chain holds.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Verification {
    /// Every record holds.
    Sound,
    /// The chain does not hold from record `seq` on (the first seq that does not hold).
    BrokenAt { seq: u64 },
}

/// The record of `entry` that follows `records`, linked to the last one.
pub fn append(records: &[Record], entry: Entry, codec: &dyn RecordCodec) -> Record {
    let prev = records
        .last()
        .map_or(GENESIS_PREV, Record::hash)
        .to_string();
    let seq = records.len() as u64 + 1;
    let hash = codec.hash(seq, &prev, &entry);
    Record::seal(seq, prev, entry, hash)
}

/// R4: each record names the previous hash and carries its own correct hash.
pub fn verify(records: &[Record], codec: &dyn RecordCodec) -> Verification {
    let mut prev = GENESIS_PREV;
    for (index, record) in records.iter().enumerate() {
        let seq = index as u64 + 1;
        let intact = record.seq() == seq
            && record.prev() == prev
            && record.hash() == codec.hash(record.seq(), record.prev(), record.entry());
        if !intact {
            return Verification::BrokenAt { seq };
        }
        prev = record.hash();
    }
    Verification::Sound
}
