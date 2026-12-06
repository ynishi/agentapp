//! Verdict: whether a transition is open to an actor, and if not, why.

use crate::domain::actor::Actor;

/// One of five answers, so a refusal carries exactly the reason it has.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Verdict {
    /// The actor may take the transition now.
    Allowed,
    /// The subject's state does not fit the transition.
    StateDiffers(String),
    /// Only a person may take it, and the actor is not one.
    NeedsHuman(String),
    /// Any other mismatch of the actor's kind (an ai-only step for a human).
    NotForActor(String),
    /// The actor's kind may, but the transition's approver is someone else.
    NeedsActor { why: String, who: Handover },
}

/// Who the step must be handed to when the running actor is not the approver.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Handover {
    /// This actor and no other.
    Named(Actor),
    /// Any actor but this one (who took the step the approver must differ from).
    OtherThan(Actor),
}
