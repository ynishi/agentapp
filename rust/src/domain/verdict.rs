//! Verdict: whether a transition is open to an actor, and if not, why.

/// One of four answers, so a refusal carries exactly the reason it has.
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
}
