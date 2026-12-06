//! The plan machine.
//!
//! (none) -new-> draft -propose-> proposed -approve-> approved -start-> doing -done-> done
//!
//! `approve` and `reject` need a human; `reject` sends a proposal back to draft.

crate::machine! {
    states {
        Draft = "draft",
        Proposed = "proposed",
        Approved = "approved",
        Doing = "doing",
        Done = "done",
    }
    ids: Numbered("P");
    transitions {
        New = "new": [] -> Draft, by [Ai, Human], keeps ["title"];
        Propose = "propose": [Draft] -> Proposed, by [Ai, Human];
        Approve = "approve": [Proposed] -> Approved, by [Human];
        Reject = "reject": [Proposed] -> Draft, by [Human];
        Start = "start": [Approved] -> Doing, by [Ai, Human];
        Done = "done": [Doing] -> Done, by [Ai, Human];
    }
}
