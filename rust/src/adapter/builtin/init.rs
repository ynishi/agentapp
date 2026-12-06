//! init: create the app's state directory under the project root.
//!
//! Safe to run again: it changes nothing the second time. The run is recorded
//! like any other, which is how a second `init` shows in the ledger.

use clap::ArgMatches;

use crate::adapter::builtin::{Builtin, BuiltinContext, Plan};
use crate::app::run::{Exec, executor};
use crate::domain::outcome::{Data, DataValue, Done, ErrorInfo};
use crate::domain::record::Scalar;

pub struct Init;

impl Builtin for Init {
    fn name(&self) -> &'static str {
        "init"
    }

    fn help(&self) -> &'static str {
        "Create the state directory of this app in the project root (safe to repeat)."
    }

    fn plan(&self, context: &BuiltinContext, _matches: &ArgMatches) -> Result<Plan, ErrorInfo> {
        let package = context.package.clone();
        let execute = executor(move |_actor, _at, records| {
            let created = records.is_empty();
            let text = if created {
                format!("initialized the state of {package}")
            } else {
                format!("{package} was already initialized; nothing changed")
            };
            let data = Data::of([
                ("app", DataValue::Scalar(Scalar::Str(package.clone()))),
                ("created", DataValue::Scalar(Scalar::Bool(created))),
            ]);
            Exec::Done(Done::new(text, data))
        });
        Ok(Plan::creating(execute))
    }
}
