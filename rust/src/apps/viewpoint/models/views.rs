//! What a viewpoint is, read from the steps its subject went through.
//!
//! The ledger keeps what each transition decided, not the viewpoint. This
//! module is the one place that turns a `Subject` into a viewpoint (`view_of`,
//! `views_of`) and says which viewpoints are in force (`in_force`). Which fields
//! a step is read for comes from the `keeps` of the machine's `propose` and
//! `revise`. Pure: it reads only the machine's names and `domain` types.

use crate::apps::viewpoint::models::machine::{CHECK, State, TITLE, Transition};
use crate::domain::fold::{Step, Subject};
use crate::domain::record::Scalar;

/// A viewpoint, with only the values its state has.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Viewpoint {
    /// Proposed and not yet in force; `proposed` is the check waiting for a decision.
    Proposed {
        id: String,
        title: String,
        proposed: String,
    },
    Active {
        id: String,
        title: String,
        check: String,
    },
    /// In force with `check` while `proposed` (a revision of it) waits for a decision.
    Revising {
        id: String,
        title: String,
        check: String,
        proposed: String,
    },
    Rejected {
        id: String,
        title: String,
    },
    Retired {
        id: String,
        title: String,
    },
    /// A subject whose steps do not make a viewpoint: what is wrong and how to
    /// go on. `state` is the state the subject is recorded in.
    Unreadable {
        id: String,
        state: String,
        why: String,
        fix: String,
    },
}

impl Viewpoint {
    pub fn id(&self) -> &str {
        match self {
            Viewpoint::Proposed { id, .. }
            | Viewpoint::Active { id, .. }
            | Viewpoint::Revising { id, .. }
            | Viewpoint::Rejected { id, .. }
            | Viewpoint::Retired { id, .. }
            | Viewpoint::Unreadable { id, .. } => id,
        }
    }

    /// The state the viewpoint is in, as the machine names it.
    pub fn state(&self) -> &str {
        match self {
            Viewpoint::Proposed { .. } => State::Proposed.as_str(),
            Viewpoint::Active { .. } => State::Active.as_str(),
            Viewpoint::Revising { .. } => State::Revising.as_str(),
            Viewpoint::Rejected { .. } => State::Rejected.as_str(),
            Viewpoint::Retired { .. } => State::Retired.as_str(),
            Viewpoint::Unreadable { state, .. } => state,
        }
    }

    /// The one split between a viewpoint that reads and one that does not:
    /// what every reader needs of a readable one, or what is wrong with the
    /// other. Callers decide readable or not only through this.
    pub fn readable(&self) -> Result<Summary<'_>, Broken<'_>> {
        match self {
            Viewpoint::Proposed { id, title, .. }
            | Viewpoint::Active { id, title, .. }
            | Viewpoint::Revising { id, title, .. }
            | Viewpoint::Rejected { id, title }
            | Viewpoint::Retired { id, title } => Ok(Summary {
                id,
                title,
                state: self.state(),
            }),
            Viewpoint::Unreadable {
                id,
                state,
                why,
                fix,
            } => Err(Broken {
                id,
                state,
                why,
                fix,
            }),
        }
    }

    /// Everything the viewpoint says besides its id and state: the title and
    /// each check it has. An unreadable subject says nothing.
    pub fn says(&self) -> Vec<&str> {
        match self {
            Viewpoint::Proposed {
                title, proposed, ..
            } => vec![title, proposed],
            Viewpoint::Active { title, check, .. } => vec![title, check],
            Viewpoint::Revising {
                title,
                check,
                proposed,
                ..
            } => vec![title, check, proposed],
            Viewpoint::Rejected { title, .. } | Viewpoint::Retired { title, .. } => vec![title],
            Viewpoint::Unreadable { .. } => Vec::new(),
        }
    }

    /// The values of a readable viewpoint, by name: its id, title, the checks it
    /// has and its state last. Each variant has exactly the values it has, so
    /// the names differ by variant. An unreadable subject has none.
    pub fn named_values(&self) -> Vec<(&'static str, &str)> {
        let state = self.state();
        match self {
            Viewpoint::Proposed {
                id,
                title,
                proposed,
            } => {
                vec![
                    ("id", id),
                    (TITLE, title),
                    ("proposed", proposed),
                    ("state", state),
                ]
            }
            Viewpoint::Active { id, title, check } => {
                vec![("id", id), (TITLE, title), (CHECK, check), ("state", state)]
            }
            Viewpoint::Revising {
                id,
                title,
                check,
                proposed,
            } => vec![
                ("id", id),
                (TITLE, title),
                (CHECK, check),
                ("proposed", proposed),
                ("state", state),
            ],
            Viewpoint::Rejected { id, title } | Viewpoint::Retired { id, title } => {
                vec![("id", id), (TITLE, title), ("state", state)]
            }
            Viewpoint::Unreadable { .. } => Vec::new(),
        }
    }
}

/// What every reader needs of a viewpoint that reads.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Summary<'a> {
    pub id: &'a str,
    pub title: &'a str,
    pub state: &'a str,
}

/// Why a subject does not read, and how to go on.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Broken<'a> {
    pub id: &'a str,
    pub state: &'a str,
    pub why: &'a str,
    pub fix: &'a str,
}

/// A viewpoint in force: its id, title and the check in force.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct InForce<'a> {
    pub id: &'a str,
    pub title: &'a str,
    pub check: &'a str,
}

/// What a step kept of one field its transition keeps.
#[derive(Clone, Debug)]
enum Slot {
    Text(String),
    /// The step kept fields, but not this one as a text.
    Missing,
    /// The step kept no fields at all: it was written before transitions kept fields.
    Bare,
}

/// `name` as `step` kept it. Each name is judged on its own, so a value the
/// step did keep still reads when another is missing (a rejected viewpoint
/// needs only its title).
fn kept(step: &Step, name: &str) -> Slot {
    if step.fields().is_empty() {
        return Slot::Bare;
    }
    match step.fields().get(name) {
        Some(Scalar::Str(text)) => Slot::Text(text.clone()),
        _ => Slot::Missing,
    }
}

/// `Bare`: a step from before fields. Anything else: the state and the values
/// the steps kept disagree, or the state is unknown.
fn unreadable(subject: &Subject, gap: Option<&Slot>) -> Viewpoint {
    let (why, fix) = match gap {
        Some(Slot::Bare) => (
            "the step that should have kept its title or check kept no fields: \
             it was written before transitions kept fields, so it cannot be read"
                .to_string(),
            "propose it again if still wanted",
        ),
        _ => (
            format!(
                "its state {:?} and the values its steps kept disagree, or the state is unknown",
                subject.state()
            ),
            "the ledger is broken; run `audit verify`",
        ),
    };
    Viewpoint::Unreadable {
        id: subject.id().to_string(),
        state: subject.state().to_string(),
        why,
        fix: fix.to_string(),
    }
}

/// The viewpoint `subject` is, by one fold over its steps.
///
/// Holds the title, the check in force and the check waiting for a decision,
/// each as a text or as why it is not there. `propose` sets the title and the
/// waiting check; `revise` sets the waiting check; `adopt` puts the waiting
/// check in force, from `proposed` or from `revising` alike; `decline`,
/// `reject` and `retire` drop it. The state then says which variant it is. An
/// `Unreadable` if a value that variant needs is not there, or the state is
/// not one this reads.
pub fn view_of(subject: &Subject) -> Viewpoint {
    match read(subject) {
        Ok(viewpoint) | Err(viewpoint) => viewpoint,
    }
}

/// Every subject as a viewpoint, in the order given.
pub fn views_of(subjects: &[Subject]) -> Vec<Viewpoint> {
    subjects.iter().map(view_of).collect()
}

fn read(subject: &Subject) -> Result<Viewpoint, Viewpoint> {
    let mut title = Slot::Missing;
    let mut forced = Slot::Missing;
    let mut pending = Slot::Missing;
    for step in subject.steps() {
        match Transition::parse(step.transition()) {
            Some(Transition::Propose) => {
                title = kept(step, TITLE);
                pending = kept(step, CHECK);
            }
            Some(Transition::Revise) => pending = kept(step, CHECK),
            Some(Transition::Adopt) => forced = std::mem::replace(&mut pending, Slot::Missing),
            Some(Transition::Decline | Transition::Reject | Transition::Retire) => {
                pending = Slot::Missing;
            }
            None => {}
        }
    }
    let need = |slot: &Slot| match slot {
        Slot::Text(text) => Ok(text.clone()),
        gap => Err(unreadable(subject, Some(gap))),
    };
    let id = subject.id().to_string();
    let title = need(&title)?;
    match State::parse(subject.state()) {
        Some(State::Proposed) => Ok(Viewpoint::Proposed {
            id,
            title,
            proposed: need(&pending)?,
        }),
        Some(State::Active) => Ok(Viewpoint::Active {
            id,
            title,
            check: need(&forced)?,
        }),
        Some(State::Revising) => Ok(Viewpoint::Revising {
            id,
            title,
            check: need(&forced)?,
            proposed: need(&pending)?,
        }),
        Some(State::Rejected) => Ok(Viewpoint::Rejected { id, title }),
        Some(State::Retired) => Ok(Viewpoint::Retired { id, title }),
        None => Err(unreadable(subject, None)),
    }
}

/// The viewpoints in force: the one place that decides which are.
///
/// A viewpoint being revised stays in force with the check it had. An
/// `Unreadable` is never claimed to be in force.
pub fn in_force(viewpoints: &[Viewpoint]) -> Vec<InForce<'_>> {
    viewpoints
        .iter()
        .filter_map(|viewpoint| match viewpoint {
            Viewpoint::Active { id, title, check }
            | Viewpoint::Revising {
                id, title, check, ..
            } => Some(InForce { id, title, check }),
            _ => None,
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::fold::project;
    use crate::domain::record::{Effect, Entry, Fields, Invocation, Record, TransitionRef};

    /// One step: the transition, the state it leads to and the fields it kept.
    type Made = (&'static str, &'static str, Fields);

    fn text(pairs: &[(&str, &str)]) -> Fields {
        Fields::of(
            pairs
                .iter()
                .map(|(name, value)| (name.to_string(), Scalar::Str(value.to_string()))),
        )
        .unwrap()
    }

    fn subject_of(steps: Vec<Made>) -> Subject {
        let records: Vec<Record> = steps
            .into_iter()
            .enumerate()
            .map(|(index, (transition, to, fields))| {
                let reference = TransitionRef::new("V-1", transition, None, to, fields);
                let invocation = Invocation::new("ai:bot", transition, vec![], "t", "v");
                Record::seal(
                    index as u64 + 1,
                    "p".to_string(),
                    Entry::Call {
                        invocation,
                        effect: Effect::Applied(reference),
                    },
                    "h".to_string(),
                )
            })
            .collect();
        project(&records).remove(0)
    }

    fn proposed_step() -> Made {
        (
            "propose",
            "proposed",
            text(&[("title", "Names"), ("check", "first")]),
        )
    }

    fn revised_step() -> Made {
        ("revise", "revising", text(&[("check", "second")]))
    }

    fn adopt(to: &'static str) -> Made {
        ("adopt", to, Fields::default())
    }

    fn is_unreadable(view: &Viewpoint) -> bool {
        view.readable().is_err()
    }

    /// The check in force of `view`, as `in_force` says it.
    fn check_in_force(view: &Viewpoint) -> Option<String> {
        in_force(std::slice::from_ref(view))
            .first()
            .map(|forced| forced.check.to_string())
    }

    #[test]
    fn a_proposal_is_proposed_with_the_check_waiting() {
        let view = view_of(&subject_of(vec![proposed_step()]));
        assert_eq!(
            view,
            Viewpoint::Proposed {
                id: "V-1".into(),
                title: "Names".into(),
                proposed: "first".into()
            }
        );
    }

    #[test]
    fn an_adopted_proposal_is_active_with_its_check_in_force() {
        let view = view_of(&subject_of(vec![proposed_step(), adopt("active")]));
        assert_eq!(check_in_force(&view).as_deref(), Some("first"));
        assert_eq!(view.state(), "active");
    }

    #[test]
    fn a_revision_keeps_the_old_check_in_force_and_waits_with_the_new() {
        let view = view_of(&subject_of(vec![
            proposed_step(),
            adopt("active"),
            revised_step(),
        ]));
        assert_eq!(
            view,
            Viewpoint::Revising {
                id: "V-1".into(),
                title: "Names".into(),
                check: "first".into(),
                proposed: "second".into()
            }
        );
    }

    #[test]
    fn adopting_a_revision_puts_the_new_check_in_force_and_declining_keeps_the_old() {
        let adopted = view_of(&subject_of(vec![
            proposed_step(),
            adopt("active"),
            revised_step(),
            adopt("active"),
        ]));
        assert_eq!(check_in_force(&adopted).as_deref(), Some("second"));
        let declined = view_of(&subject_of(vec![
            proposed_step(),
            adopt("active"),
            revised_step(),
            ("decline", "active", Fields::default()),
        ]));
        assert_eq!(check_in_force(&declined).as_deref(), Some("first"));
    }

    #[test]
    fn a_rejected_and_a_retired_viewpoint_have_only_a_title() {
        let rejected = view_of(&subject_of(vec![
            proposed_step(),
            ("reject", "rejected", Fields::default()),
        ]));
        assert_eq!(
            rejected,
            Viewpoint::Rejected {
                id: "V-1".into(),
                title: "Names".into()
            }
        );
        let retired = view_of(&subject_of(vec![
            proposed_step(),
            adopt("active"),
            ("retire", "retired", Fields::default()),
        ]));
        assert_eq!(retired.state(), "retired");
        assert_eq!(retired.readable().unwrap().title, "Names");
    }

    #[test]
    fn a_step_that_kept_no_fields_is_unreadable_and_says_to_propose_again() {
        let view = view_of(&subject_of(vec![(
            "propose",
            "proposed",
            Fields::default(),
        )]));
        let Viewpoint::Unreadable {
            why, fix, state, ..
        } = view
        else {
            panic!("expected unreadable");
        };
        assert_eq!(state, "proposed");
        assert!(why.contains("written before transitions kept fields"));
        assert_eq!(fix, "propose it again if still wanted");
    }

    #[test]
    fn a_state_the_steps_do_not_support_is_unreadable_as_a_broken_ledger() {
        // Active, but nothing was ever adopted: no check is in force.
        let view = view_of(&subject_of(vec![
            proposed_step(),
            ("adopt", "active", Fields::default()),
            ("decline", "active", Fields::default()),
        ]));
        assert!(!is_unreadable(&view), "the adopted check is still in force");
        let broken = view_of(&subject_of(vec![("retire", "active", Fields::default())]));
        let Viewpoint::Unreadable { why, fix, .. } = broken else {
            panic!("expected unreadable");
        };
        assert!(why.contains("disagree"));
        assert_eq!(fix, "the ledger is broken; run `audit verify`");
    }

    #[test]
    fn an_unknown_state_is_unreadable_even_with_a_title() {
        let view = view_of(&subject_of(vec![(
            "propose",
            "mystery",
            text(&[("title", "Names"), ("check", "c")]),
        )]));
        assert!(is_unreadable(&view));
        assert_eq!(view.state(), "mystery");
        assert_eq!(view.readable().unwrap_err().state, "mystery");
    }

    #[test]
    fn a_value_that_is_not_a_text_is_missing() {
        let fields = Fields::of([
            ("title", Scalar::Str("Names".into())),
            ("check", Scalar::Int(3)),
        ])
        .unwrap();
        let view = view_of(&subject_of(vec![("propose", "proposed", fields)]));
        assert!(is_unreadable(&view));
    }

    #[test]
    fn only_active_and_revising_are_in_force() {
        let active = view_of(&subject_of(vec![proposed_step(), adopt("active")]));
        let revising = view_of(&subject_of(vec![
            proposed_step(),
            adopt("active"),
            revised_step(),
        ]));
        let proposed = view_of(&subject_of(vec![proposed_step()]));
        let broken = view_of(&subject_of(vec![("retire", "active", Fields::default())]));
        let all = [active.clone(), revising.clone(), proposed, broken];
        let forced = in_force(&all);
        assert_eq!(forced.len(), 2);
        assert_eq!((forced[0].id, forced[0].check), ("V-1", "first"));
        assert_eq!((forced[1].id, forced[1].check), ("V-1", "first"));
        assert_eq!(forced[1].title, "Names");
    }
}
