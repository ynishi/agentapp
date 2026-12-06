//! Actor: who runs a command, an AI or a human, and under which name.

use std::fmt;

use anyhow::{Result, bail};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum ActorKind {
    Ai,
    Human,
}

impl ActorKind {
    pub const fn as_str(self) -> &'static str {
        match self {
            ActorKind::Ai => "ai",
            ActorKind::Human => "human",
        }
    }
}

/// Only a person may act: the kinds are exactly `{Human}`.
///
/// This is the one place that decides it, whoever is asking: the actor that
/// runs now does not matter, so an AI's step that needs a person and a
/// person's own step are both human only.
pub fn human_only(kinds: &[ActorKind]) -> bool {
    !kinds.is_empty() && kinds.iter().all(|kind| *kind == ActorKind::Human)
}

/// Who runs a command. Built only by `Actor::parse`, so the name is never empty.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Actor {
    kind: ActorKind,
    name: String,
}

impl Actor {
    /// Parse `human:alice` or `ai:bot`. Blank text gives the default `ai:unknown`
    /// (an actor that is not stated is an AI; a human must be stated). A
    /// malformed value is an error rather than silently becoming something else.
    pub fn parse(text: &str) -> Result<Actor> {
        let text = text.trim();
        if text.is_empty() {
            return Ok(Actor {
                kind: ActorKind::Ai,
                name: "unknown".to_string(),
            });
        }
        let Some((kind_text, name)) = text.split_once(':') else {
            bail!("actor must look like 'human:<name>' or 'ai:<name>', got {text:?}");
        };
        let kind = match kind_text {
            "ai" => ActorKind::Ai,
            "human" => ActorKind::Human,
            _ => bail!("actor must look like 'human:<name>' or 'ai:<name>', got {text:?}"),
        };
        let name = name.trim();
        if name.is_empty() {
            bail!("actor must look like 'human:<name>' or 'ai:<name>', got {text:?}");
        }
        Ok(Actor {
            kind,
            name: name.to_string(),
        })
    }

    pub fn kind(&self) -> ActorKind {
        self.kind
    }

    pub fn name(&self) -> &str {
        &self.name
    }
}

impl fmt::Display for Actor {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}:{}", self.kind.as_str(), self.name)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn human_only_is_exactly_human() {
        assert!(human_only(&[ActorKind::Human]));
        assert!(!human_only(&[ActorKind::Ai, ActorKind::Human]));
        assert!(!human_only(&[ActorKind::Ai]));
        assert!(!human_only(&[]));
    }

    #[test]
    fn parse_reads_a_good_actor() {
        let actor = Actor::parse("human:alice").unwrap();
        assert_eq!(actor.kind(), ActorKind::Human);
        assert_eq!(actor.name(), "alice");
        assert_eq!(actor.to_string(), "human:alice");
    }

    #[test]
    fn parse_of_blank_is_the_default_ai() {
        assert_eq!(Actor::parse("  ").unwrap().to_string(), "ai:unknown");
        assert_eq!(Actor::parse("").unwrap().to_string(), "ai:unknown");
    }

    #[test]
    fn parse_refuses_a_malformed_actor() {
        assert!(Actor::parse("alice").is_err());
        assert!(Actor::parse("robot:x").is_err());
        assert!(Actor::parse("human:").is_err());
        assert!(Actor::parse("human:  ").is_err());
    }
}
