//! The viewpoint machine.
//!
//! (none) -propose-> proposed -adopt-> active -revise-> revising
//!                       |               |  ^             |
//!                       |               |  +--- adopt ---+
//!                       |               |  +-- decline --+
//!                       |               |                |
//!                       +-reject->      +-----retire-----+--> retired
//!                        rejected         (from active or revising)
//!
//! `propose` and `revise` are open to an AI. Everything else needs a human:
//! `adopt` puts a proposal (or a revision) in force, `reject` ends a proposal
//! in `rejected`, `decline` drops a revision and keeps the previous check, and
//! `retire` takes a viewpoint out of force. The check in force stays in force
//! while a viewpoint is `revising`, so an AI can change what is proposed but can
//! no longer take a viewpoint out of force on its own.
//!
//! This declaration is the one place the names of the states, the transitions
//! and the fields a transition keeps are written. `views` and the commands in
//! `application` read the fields back through the constants below.

/// The name of the title that `propose` keeps.
pub const TITLE: &str = "title";
/// The name of the check that `propose` and `revise` keep.
pub const CHECK: &str = "check";

crate::machine! {
    states {
        Proposed = "proposed",
        Active = "active",
        Revising = "revising",
        Rejected = "rejected",
        Retired = "retired",
    }
    ids: Numbered("V");
    transitions {
        Propose = "propose": [] -> Proposed, by [Ai, Human], keeps [TITLE, CHECK];
        Adopt = "adopt": [Proposed, Revising] -> Active, by [Human];
        Reject = "reject": [Proposed] -> Rejected, by [Human];
        Revise = "revise": [Active] -> Revising, by [Ai, Human], keeps [CHECK];
        Decline = "decline": [Revising] -> Active, by [Human];
        Retire = "retire": [Active, Revising] -> Retired, by [Human];
    }
}
