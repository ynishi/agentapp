//! VersionSource adapter: the crate's version and the hash of the flow file.
//!
//! A run is recorded under it, so a changed flow file leaves an app-changed
//! record before the first run that used it.

use crate::app::ports::VersionSource;

pub struct FlowVersion {
    text: String,
}

impl FlowVersion {
    pub fn new(digest: &str) -> FlowVersion {
        FlowVersion {
            text: format!("{}+flow.{digest}", env!("CARGO_PKG_VERSION")),
        }
    }
}

impl VersionSource for FlowVersion {
    fn app_version(&self) -> String {
        self.text.clone()
    }
}
