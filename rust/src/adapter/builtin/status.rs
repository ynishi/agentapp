//! status: each subject's current state and the commands allowed now.
//!
//! The state is folded from the ledger (R2) and the steps come from the machine
//! for the running actor (R3), so what is listed as allowed is allowed for
//! whoever asked.

use clap::{Arg, ArgMatches, Command as ClapCommand};

use crate::adapter::builtin::{Builtin, BuiltinContext, Plan};
use crate::adapter::contract::Role;
use crate::adapter::envelope::{StepAccess, StepView, status_data, step_view};
use crate::app::run::{Exec, executor};
use crate::domain::actor::Actor;
use crate::domain::fold::{project, taken};
use crate::domain::machine::{Taken, next_steps};
use crate::domain::outcome::{Data, Done, ErrorInfo, FailedRun};

pub struct Status;

fn views(
    context: &BuiltinContext,
    actor: &Actor,
    state: Option<&str>,
    subject: Option<&str>,
    taken: &[Taken],
) -> Vec<StepView> {
    next_steps(context.machine, state, actor, subject, taken)
        .iter()
        .map(|step| step_view(step, &context.specs, &context.launch))
        .collect()
}

/// One line of the text: the subject, its state, and the commands by who may take them.
fn line(subject: &str, state: &str, views: &[StepView]) -> String {
    let mut allowed: Vec<&str> = Vec::new();
    let mut needs: Vec<&str> = Vec::new();
    let mut other: Vec<&str> = Vec::new();
    let mut another: Vec<&str> = Vec::new();
    for view in views {
        match view.access {
            StepAccess::MayTake => allowed.push(&view.command),
            StepAccess::HumanStep(_) => needs.push(&view.command),
            StepAccess::OtherActorStep => other.push(&view.command),
            StepAccess::ActorStep(_) => another.push(&view.command),
        }
    }
    let mut parts = vec![format!("{subject}: {state}")];
    parts.push(format!(
        "allowed: {}",
        if allowed.is_empty() {
            "nothing".to_string()
        } else {
            allowed.join(", ")
        }
    ));
    if !needs.is_empty() {
        parts.push(format!("needs a human: {}", needs.join(", ")));
    }
    if !another.is_empty() {
        parts.push(format!("needs another actor: {}", another.join(", ")));
    }
    if !other.is_empty() {
        parts.push(format!("not for this actor: {}", other.join(", ")));
    }
    parts.join("; ")
}

impl Builtin for Status {
    fn name(&self) -> &'static str {
        "status"
    }

    fn help(&self) -> &'static str {
        "Show each subject's current state and the commands allowed now."
    }

    fn role(&self) -> Role {
        Role::Reads
    }

    fn args(&self, command: ClapCommand) -> ClapCommand {
        command.arg(Arg::new("subject").help("Show only this subject."))
    }

    fn plan(&self, context: &BuiltinContext, matches: &ArgMatches) -> Result<Plan, ErrorInfo> {
        let wanted = matches.get_one::<String>("subject").cloned();
        let context = context.clone();
        let execute = executor(move |actor, _at, records| {
            // One fold for every subject.
            let subjects = project(records);
            if let Some(wanted) = &wanted {
                if !subjects.iter().any(|subject| subject.id() == wanted) {
                    let error = ErrorInfo::new(
                        format!("no subject named '{wanted}'"),
                        "no applied transition names it",
                        "run status without a subject to list the subjects that exist",
                    );
                    return Exec::Failed(FailedRun::new(error, 1, Data::default(), ""));
                }
            }
            let mut entries: Vec<(String, Option<String>, Vec<StepView>)> = Vec::new();
            let mut lines: Vec<String> = Vec::new();
            for subject in subjects.iter().filter(|subject| {
                wanted
                    .as_deref()
                    .is_none_or(|wanted| subject.id() == wanted)
            }) {
                let history = taken(records, subject.id());
                let steps = views(
                    &context,
                    actor,
                    Some(subject.state()),
                    Some(subject.id()),
                    &history,
                );
                lines.push(line(subject.id(), subject.state(), &steps));
                entries.push((
                    subject.id().to_string(),
                    Some(subject.state().to_string()),
                    steps,
                ));
            }
            // The steps that make a new subject, as the actor may take them now.
            let new = views(&context, actor, None, None, &[]);
            let text = if lines.is_empty() {
                "no subjects yet".to_string()
            } else {
                lines.join("\n")
            };
            Exec::Done(Done::new(text, status_data(&entries, &new)))
        });
        Ok(Plan::sound(execute))
    }
}
