//! guide: the machine's states and transitions, the commands that take them and who may.
//!
//! Listed in work order: from the transitions that create a subject, then each
//! state's outgoing transitions in turn, and last whatever cannot be reached.
//! What it prints is the app's `AppContract`: the data is `contract_data` of
//! it, and the text is one line per transition, with the line to hand a person
//! under each transition only a person may take.

use clap::ArgMatches;

use crate::adapter::builtin::{Builtin, BuiltinContext, Plan};
use crate::adapter::contract::{HandOff, Role, TransitionEntry, Who, app_contract};
use crate::adapter::envelope::contract_data;
use crate::app::run::{Exec, executor};
use crate::domain::outcome::{Done, ErrorInfo};

pub struct Guide;

fn text_lines(entry: &TransitionEntry) -> Vec<String> {
    let source = if entry.from_states.is_empty() {
        "(new)".to_string()
    } else {
        entry.from_states.join(" | ")
    };
    let kinds = match &entry.who {
        Who::HumanOnly { .. } => "human only".to_string(),
        Who::Open { actors } => actors
            .iter()
            .map(|kind| kind.as_str())
            .collect::<Vec<_>>()
            .join(" or "),
    };
    let commands = if entry.taken_by.is_empty() {
        "no command yet".to_string()
    } else {
        entry.taken_by.join(", ")
    };
    let mut lines = vec![format!(
        "{}: {source} -> {} [{kinds}] via {commands}",
        entry.name, entry.to_state
    )];
    if let Who::HumanOnly {
        hand_off: HandOff::PersonLine(line),
    } = &entry.who
    {
        lines.push(format!("  hand off: {line}"));
    }
    lines
}

impl Builtin for Guide {
    fn name(&self) -> &'static str {
        "guide"
    }

    fn help(&self) -> &'static str {
        "Show the states and transitions, their commands and who may take them."
    }

    fn role(&self) -> Role {
        Role::Reads
    }

    fn plan(&self, context: &BuiltinContext, _matches: &ArgMatches) -> Result<Plan, ErrorInfo> {
        let context = context.clone();
        let execute = executor(move |_actor, _at, _records| {
            let contract = app_contract(
                &context.package,
                &context.summary,
                context.machine,
                &context.specs,
                &context.builtin_specs,
                &context.launch,
            );
            let mut lines = vec![format!("states: {}", contract.states.join(", "))];
            lines.extend(contract.transitions.iter().flat_map(text_lines));
            Exec::Done(Done::new(lines.join("\n"), contract_data(&contract)))
        });
        Ok(Plan::sound(execute))
    }
}
