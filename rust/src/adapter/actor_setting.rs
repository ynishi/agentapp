//! ActorSource adapter: the actor setting the entry point read from the environment.

use anyhow::Result;

use crate::app::ports::ActorSource;
use crate::domain::actor::Actor;

/// The value of the actor setting, as the entry point read it (`None` when unset).
///
/// The adapter never reads the environment itself: the main program does, and
/// hands the value over.
pub struct SettingActor {
    value: Option<String>,
}

impl SettingActor {
    pub fn new(value: Option<String>) -> SettingActor {
        SettingActor { value }
    }
}

impl ActorSource for SettingActor {
    /// `human:<name>` or `ai:<name>`; absent gives the default actor. A
    /// malformed value is an error.
    fn actor(&self) -> Result<Actor> {
        Actor::parse(self.value.as_deref().unwrap_or(""))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_unset_setting_is_the_default_actor() {
        let actor = SettingActor::new(None).actor().unwrap();
        assert_eq!(actor.to_string(), "ai:unknown");
    }

    #[test]
    fn a_set_value_is_parsed_and_a_bad_one_is_an_error() {
        let actor = SettingActor::new(Some("human:alice".to_string()))
            .actor()
            .unwrap();
        assert_eq!(actor.to_string(), "human:alice");
        assert!(
            SettingActor::new(Some("alice".to_string()))
                .actor()
                .is_err()
        );
    }
}
