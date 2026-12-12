//! Fold: records folded into the subjects that exist, and the next subject id.

use crate::domain::actor::Actor;
use crate::domain::machine::Taken;
use crate::domain::record::{Effect, Entry, Fields, Invocation, Record, TransitionRef};

/// A `TransitionRef` without the subject, stacked inside a subject.
#[derive(Clone, Debug, PartialEq)]
pub struct Step {
    transition: String,
    from_state: Option<String>,
    to_state: String,
    fields: Fields,
}

impl Step {
    pub fn transition(&self) -> &str {
        &self.transition
    }

    pub fn from_state(&self) -> Option<&str> {
        self.from_state.as_deref()
    }

    pub fn to_state(&self) -> &str {
        &self.to_state
    }

    pub fn fields(&self) -> &Fields {
        &self.fields
    }
}

/// A subject as the ledger leaves it: its state and the steps that led to it.
///
/// `steps` are the applied transitions, oldest first. A reader that needs more
/// than the latest value of a field reads the steps itself.
#[derive(Clone, Debug, PartialEq)]
pub struct Subject {
    id: String,
    state: String,
    steps: Vec<Step>,
}

impl Subject {
    pub fn id(&self) -> &str {
        &self.id
    }

    pub fn state(&self) -> &str {
        &self.state
    }

    pub fn steps(&self) -> &[Step] {
        &self.steps
    }

    /// For each field, the value the last step that kept it left, whatever it means.
    pub fn last_kept(&self) -> Fields {
        self.steps
            .iter()
            .fold(Fields::default(), |kept, step| kept.overlaid(&step.fields))
    }
}

/// A record that applied a transition: the record, what ran, and the transition.
#[derive(Clone, Copy, Debug)]
pub struct AppliedStep<'a> {
    pub record: &'a Record,
    pub invocation: &'a Invocation,
    pub reference: &'a TransitionRef,
}

/// The records that applied a transition, oldest first, and nothing else.
///
/// The one place that answers which records applied a transition: only a call
/// whose effect is `Applied` did.
pub fn applied(records: &[Record]) -> Vec<AppliedStep<'_>> {
    records
        .iter()
        .filter_map(|record| match record.entry() {
            Entry::Call {
                invocation,
                effect: Effect::Applied(reference),
            } => Some(AppliedStep {
                record,
                invocation,
                reference,
            }),
            Entry::Call { .. } | Entry::AppChanged { .. } => None,
        })
        .collect()
}

/// Who took which transition on `subject`, oldest first: the one place it is
/// built. A record whose actor does not read as an actor is kept as unreadable,
/// never dropped.
pub fn taken(records: &[Record], subject: &str) -> Vec<Taken> {
    applied(records)
        .into_iter()
        .filter(|step| step.reference.subject() == subject)
        .map(|step| {
            let transition = step.reference.transition();
            match Actor::parse(step.invocation.actor()) {
                Ok(actor) => Taken::new(transition, actor),
                Err(_) => Taken::unreadable(transition),
            }
        })
        .collect()
}

/// R2: fold the records into the subjects that exist, in order of first appearance.
///
/// Only applied transitions are read. Each one adds a `Step` to its subject,
/// in order; a subject's state is the `to_state` of its last step.
pub fn project(records: &[Record]) -> Vec<Subject> {
    let mut subjects: Vec<Subject> = Vec::new();
    for step in applied(records) {
        let reference = step.reference;
        let stacked = Step {
            transition: reference.transition().to_string(),
            from_state: reference.from_state().map(str::to_string),
            to_state: reference.to_state().to_string(),
            fields: reference.fields().clone(),
        };
        let known = subjects.iter().position(|s| s.id == reference.subject());
        match known {
            Some(index) => {
                let subject = &mut subjects[index];
                subject.state = stacked.to_state.clone();
                subject.steps.push(stacked);
            }
            None => subjects.push(Subject {
                id: reference.subject().to_string(),
                state: stacked.to_state.clone(),
                steps: vec![stacked],
            }),
        }
    }
    subjects
}

/// The subject's state, derived from the records; `None` if it has none.
pub fn fold<'a>(records: &'a [Record], subject: &str) -> Option<&'a str> {
    applied(records)
        .into_iter()
        .filter(|step| step.reference.subject() == subject)
        .last()
        .map(|step| step.reference.to_state())
}

/// The number in `<prefix>-<n>`, if `id` is exactly that with `n` a positive integer.
///
/// `V-01`, `V-1a` and an id of another prefix have no number.
fn number_of(prefix: &str, id: &str) -> Option<u64> {
    let digits = id.strip_prefix(prefix)?.strip_prefix('-')?;
    let mut chars = digits.chars();
    let first = chars.next()?;
    if !('1'..='9').contains(&first) || !chars.all(|c| c.is_ascii_digit()) {
        return None;
    }
    digits.parse().ok()
}

/// One past the highest number among the ids of `prefix`; `<prefix>-1` if none.
///
/// Ids of another shape are ignored. This is the only place that decides what
/// the next id is.
pub fn next_id(subjects: &[Subject], prefix: &str) -> String {
    let highest = subjects
        .iter()
        .filter_map(|subject| number_of(prefix, &subject.id))
        .max()
        .unwrap_or(0);
    format!("{prefix}-{}", highest + 1)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::record::{Scalar, Status};

    fn applied_record(
        seq: u64,
        subject: &str,
        transition: &str,
        from: Option<&str>,
        to: &str,
        fields: Fields,
    ) -> Record {
        let reference = TransitionRef::new(subject, transition, from, to, fields);
        let invocation =
            Invocation::new("ai:bot", transition, vec![subject.to_string()], "t", "v1");
        Record::seal(
            seq,
            "p".to_string(),
            Entry::Call {
                invocation,
                effect: Effect::Applied(reference),
            },
            "h".to_string(),
        )
    }

    fn title(text: &str) -> Fields {
        Fields::of([("title", Scalar::Str(text.to_string()))]).unwrap()
    }

    fn sample() -> Vec<Record> {
        let refused = Record::seal(
            3,
            "p".to_string(),
            Entry::Call {
                invocation: Invocation::new("ai:bot", "approve", vec![], "t", "v1"),
                effect: Effect::Unapplied(Status::Refused),
            },
            "h".to_string(),
        );
        vec![
            applied_record(1, "P-1", "new", None, "draft", title("first")),
            applied_record(2, "V-1", "new", None, "draft", Fields::default()),
            refused,
            applied_record(
                4,
                "P-1",
                "propose",
                Some("draft"),
                "proposed",
                Fields::default(),
            ),
            applied_record(
                5,
                "P-1",
                "revise",
                Some("proposed"),
                "proposed",
                title("second"),
            ),
        ]
    }

    #[test]
    fn project_folds_in_order_of_first_appearance() {
        let subjects = project(&sample());
        let ids: Vec<&str> = subjects.iter().map(Subject::id).collect();
        assert_eq!(ids, ["P-1", "V-1"]);
        assert_eq!(subjects[0].state(), "proposed");
        assert_eq!(subjects[0].steps().len(), 3);
        assert_eq!(subjects[0].steps()[0].transition(), "new");
        assert_eq!(subjects[1].state(), "draft");
    }

    #[test]
    fn fold_reads_the_last_applied_state() {
        let records = sample();
        assert_eq!(fold(&records, "P-1"), Some("proposed"));
        assert_eq!(fold(&records, "V-1"), Some("draft"));
        assert_eq!(fold(&records, "P-9"), None);
        assert_eq!(applied(&records).len(), 4);
    }

    #[test]
    fn taken_lists_the_actors_of_one_subject_in_order() {
        let records = sample();
        let steps = taken(&records, "P-1");
        let names: Vec<&str> = steps.iter().map(Taken::transition).collect();
        assert_eq!(names, ["new", "propose", "revise"]);
        assert!(
            steps
                .iter()
                .all(|step| step.actor().map(ToString::to_string).as_deref() == Some("ai:bot"))
        );
        assert_eq!(taken(&records, "V-1").len(), 1);
        assert!(taken(&records, "P-9").is_empty());
    }

    #[test]
    fn last_kept_takes_the_last_value_of_each_field() {
        let subjects = project(&sample());
        let kept = subjects[0].last_kept();
        assert_eq!(kept.get("title"), Some(&Scalar::Str("second".to_string())));
        assert!(subjects[1].last_kept().is_empty());
    }

    #[test]
    fn next_id_is_one_past_the_highest_number_of_the_prefix() {
        let mut records = sample();
        records.push(applied_record(
            6,
            "P-7",
            "new",
            None,
            "draft",
            Fields::default(),
        ));
        records.push(applied_record(
            7,
            "P-01",
            "new",
            None,
            "draft",
            Fields::default(),
        ));
        records.push(applied_record(
            8,
            "P-9x",
            "new",
            None,
            "draft",
            Fields::default(),
        ));
        let subjects = project(&records);
        assert_eq!(next_id(&subjects, "P"), "P-8");
        assert_eq!(next_id(&subjects, "V"), "V-2");
        assert_eq!(next_id(&subjects, "Q"), "Q-1");
        assert_eq!(next_id(&[], "P"), "P-1");
    }
}
