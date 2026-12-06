//! VersionSource adapter: the crate's own version.
//!
//! A hash of the framework's and the app's source comes later; until then the
//! version a run is recorded under is the crate's.

use crate::app::ports::VersionSource;

pub struct CrateVersion;

impl VersionSource for CrateVersion {
    fn app_version(&self) -> String {
        env!("CARGO_PKG_VERSION").to_string()
    }
}
