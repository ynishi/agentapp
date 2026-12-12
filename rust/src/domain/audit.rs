//! Audit: what the ledger's records say, read as values.
//!
//! Pure functions over records. They read nothing and write nothing; the
//! built-in `audit` command hands them the records the run read under the lock.
//! A subject's records are those whose applied transition names it (`applied`):
//! a refused or failed run applied no transition, so it belongs to no subject
//! here. Whether the chain holds is `app::chain::verify`'s answer; `chain_result`
//! only gives it the shape `audit verify` reports.

use crate::domain::fold::applied;
use crate::domain::record::Record;

/// One applied transition of a subject: who, when, under which app version.
/// It knows nothing of the wire.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct WhyEntry {
    pub seq: u64,
    pub actor: String,
    pub time: String,
    pub command: String,
    pub transition: String,
    pub from_state: Option<String>,
    pub to_state: String,
    pub app_version: String,
    /// The record was made under another app version than now.
    pub version_differs: bool,
}

/// What `audit verify` reports of a ledger that could be read.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum VerifyResult {
    /// The chain holds over `records` records. `head` is the hash of the last
    /// one, and `None` only for an empty ledger.
    Verified {
        records: usize,
        head: Option<String>,
    },
    /// The chain does not hold over `records` records; `broken_seq` is the
    /// first record that does not hold.
    Broken { records: usize, broken_seq: u64 },
}

/// The records, oldest first; only a subject's, and only the last `tail`.
pub fn log<'a>(
    records: &'a [Record],
    subject: Option<&str>,
    tail: Option<usize>,
) -> Vec<&'a Record> {
    let mut chosen: Vec<&Record> = match subject {
        None => records.iter().collect(),
        Some(subject) => applied(records)
            .into_iter()
            .filter(|step| step.reference.subject() == subject)
            .map(|step| step.record)
            .collect(),
    };
    if let Some(tail) = tail {
        chosen.drain(..chosen.len().saturating_sub(tail));
    }
    chosen
}

/// The history of `subject`: each applied transition, oldest first.
pub fn why(records: &[Record], subject: &str, current_version: &str) -> Vec<WhyEntry> {
    applied(records)
        .into_iter()
        .filter(|step| step.reference.subject() == subject)
        .map(|step| WhyEntry {
            seq: step.record.seq(),
            actor: step.invocation.actor().to_string(),
            time: step.invocation.time().to_string(),
            command: step.invocation.command().to_string(),
            transition: step.reference.transition().to_string(),
            from_state: step.reference.from_state().map(str::to_string),
            to_state: step.reference.to_state().to_string(),
            app_version: step.invocation.app_version().to_string(),
            version_differs: step.invocation.app_version() != current_version,
        })
        .collect()
}

/// The report of a chain over `records`, given where it breaks (`None`: it holds).
pub fn chain_result(records: &[Record], broken_at: Option<u64>) -> VerifyResult {
    match broken_at {
        None => VerifyResult::Verified {
            records: records.len(),
            head: records.last().map(|last| last.hash().to_string()),
        },
        Some(broken_seq) => VerifyResult::Broken {
            records: records.len(),
            broken_seq,
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::record::{Effect, Entry, Fields, Invocation, Status, TransitionRef};

    fn call(seq: u64, command: &str, version: &str, effect: Effect) -> Record {
        let invocation = Invocation::new("ai:bot", command, vec![], "t", version);
        Record::seal(
            seq,
            "p".to_string(),
            Entry::Call { invocation, effect },
            format!("h{seq}"),
        )
    }

    fn applied_to(subject: &str, transition: &str, from: Option<&str>, to: &str) -> Effect {
        Effect::Applied(TransitionRef::new(
            subject,
            transition,
            from,
            to,
            Fields::default(),
        ))
    }

    fn sample() -> Vec<Record> {
        vec![
            call(1, "new", "v1", applied_to("P-1", "new", None, "draft")),
            call(2, "new", "v1", applied_to("P-2", "new", None, "draft")),
            call(3, "approve", "v1", Effect::Unapplied(Status::Refused)),
            call(
                4,
                "propose",
                "v2",
                applied_to("P-1", "propose", Some("draft"), "proposed"),
            ),
            call(5, "hello", "v2", Effect::Unapplied(Status::Ok)),
        ]
    }

    fn seqs(records: &[&Record]) -> Vec<u64> {
        records.iter().map(|record| record.seq()).collect()
    }

    #[test]
    fn log_gives_every_record_a_subjects_or_the_last_few() {
        let records = sample();
        assert_eq!(seqs(&log(&records, None, None)), [1, 2, 3, 4, 5]);
        assert_eq!(seqs(&log(&records, Some("P-1"), None)), [1, 4]);
        assert_eq!(seqs(&log(&records, None, Some(2))), [4, 5]);
        assert_eq!(seqs(&log(&records, Some("P-1"), Some(1))), [4]);
        assert_eq!(seqs(&log(&records, None, Some(0))), Vec::<u64>::new());
        assert_eq!(seqs(&log(&records, None, Some(99))), [1, 2, 3, 4, 5]);
        assert!(log(&records, Some("P-9"), None).is_empty());
    }

    #[test]
    fn why_lists_a_subjects_applied_transitions_and_marks_another_version() {
        let records = sample();
        let history = why(&records, "P-1", "v2");
        assert_eq!(history.len(), 2);
        assert_eq!(history[0].seq, 1);
        assert_eq!(history[0].from_state, None);
        assert!(history[0].version_differs);
        assert_eq!(history[1].transition, "propose");
        assert_eq!(history[1].to_state, "proposed");
        assert!(!history[1].version_differs);
        assert!(why(&records, "P-9", "v2").is_empty());
    }

    #[test]
    fn a_chain_result_names_the_head_or_the_first_broken_record() {
        let records = sample();
        assert_eq!(
            chain_result(&records, None),
            VerifyResult::Verified {
                records: 5,
                head: Some("h5".to_string())
            }
        );
        assert_eq!(
            chain_result(&[], None),
            VerifyResult::Verified {
                records: 0,
                head: None
            }
        );
        assert_eq!(
            chain_result(&records, Some(4)),
            VerifyResult::Broken {
                records: 5,
                broken_seq: 4
            }
        );
    }
}
