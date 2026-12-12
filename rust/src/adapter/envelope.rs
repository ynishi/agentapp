//! The envelope: the one object a run prints, and the one place its form is decided.
//!
//! The domain hands over an `Outcome` made of domain values. Here it becomes
//! what leaves the process: each next step gets the command that takes it
//! (from `contract`) and, for a step that needs a human, the line to hand to
//! them. A step is a plain value first (`StepView`), so a caller that needs the
//! steps (`status`) and the printer (`dumps`) read the same thing. The whole is
//! written as one JSON line with its keys sorted.
//!
//! The JSON form is the wire DTOs below. A key that is present only sometimes
//! (`needs`, `hand_off`, `flag`, `takes_value`) is a variant of its own, not an
//! omitted key. The domain's names are never the wire's keys: `ErrorInfo` and
//! `StateChange` are each mapped to a DTO of their own.

use serde::Serialize;
use serde_json::{Map, Value};

use crate::adapter::contract::{
    AppContract, CommandSpec, HandOff, Launch, OtherCommand, Param, Who, Word, actor_hand_off_line,
    command_line, hand_off_line,
};
use crate::domain::outcome::{
    Data, DataValue, ErrorInfo, NextStep, Outcome, RunResult, StateChange,
};
use crate::domain::record::Scalar;
use crate::domain::verdict::{Handover, Verdict};

/// How a step looks to the running actor.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum StepAccess {
    /// The running actor may take the step.
    MayTake,
    /// Only a person may take it, and the running actor is not one.
    /// `HandOff` says whether a line can be handed to a person.
    HumanStep(HandOff),
    /// The step is for another kind of actor than the running one.
    OtherActorStep,
    /// The running actor's kind may, but the step's approver is someone else.
    ActorStep(ActorNeed),
}

/// Whom a step needing a specific approver is handed to, with the line if there is one.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ActorNeed {
    /// One named actor (wire `needs: "named actor"`).
    Named(HandOff),
    /// Any actor but one (wire `needs: "another actor"`).
    Another(HandOff),
}

/// A next step as it leaves the process: what to run (`argv` is the command
/// name and the words it needs), every argument it accepts (`params`), and how
/// it looks to the running actor. The hand-off line goes on the wire only for
/// a `HumanStep` (`step_wire`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StepView {
    pub command: String,
    pub transition: String,
    pub actor: String,
    pub effect: String,
    pub argv: Vec<Word>,
    pub params: Vec<Param>,
    pub access: StepAccess,
}

fn actor_of(step: &NextStep) -> String {
    match step.actors() {
        [only] => only.as_str().to_string(),
        _ => "any".to_string(),
    }
}

/// The step with its command: what to run, what to fill in, and for a human,
/// the line.
pub fn step_view(step: &NextStep, specs: &[CommandSpec], launch: &Launch) -> StepView {
    let route = command_line(step.transition(), step.subject(), specs);
    let access = match step.verdict() {
        Verdict::Allowed => StepAccess::MayTake,
        Verdict::NeedsHuman(_) => StepAccess::HumanStep(hand_off_line(&route, launch)),
        // A step is listed only when the state fits, so `StateDiffers` is never
        // one; it is read like a step for another kind of actor.
        Verdict::NeedsActor { who, .. } => {
            let handed = actor_hand_off_line(&route, launch, who);
            StepAccess::ActorStep(match who {
                Handover::Named(_) => ActorNeed::Named(handed),
                Handover::OtherThan(_) => ActorNeed::Another(handed),
            })
        }
        Verdict::NotForActor(_) | Verdict::StateDiffers(_) => StepAccess::OtherActorStep,
    };
    let line = route.into_line();
    StepView {
        command: line.command(),
        transition: step.transition().to_string(),
        actor: actor_of(step),
        effect: step.effect().to_string(),
        argv: line.argv(),
        params: line.params,
        access,
    }
}

/// A word the caller types as it is is a string; one it must supply is a slot.
#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum WordWire {
    Text(String),
    Slot { slot: String },
}

fn word_wire(word: &Word) -> WordWire {
    match word {
        Word::Literal(text) | Word::SubjectWord(text) => WordWire::Text(text.clone()),
        Word::Slot(param) => WordWire::Slot {
            slot: param.clone(),
        },
    }
}

#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum ParamWire {
    Positional {
        choices: Option<Vec<String>>,
        help: String,
        kind: &'static str,
        name: String,
        required: bool,
    },
    Flagged {
        choices: Option<Vec<String>>,
        flag: String,
        help: String,
        kind: &'static str,
        name: String,
        required: bool,
        takes_value: bool,
    },
}

fn param_wire(param: &Param) -> ParamWire {
    match param {
        Param::Positional {
            name,
            required,
            help,
            choices,
        } => ParamWire::Positional {
            choices: choices.clone(),
            help: help.clone(),
            kind: "positional",
            name: name.clone(),
            required: *required,
        },
        Param::Flagged {
            name,
            flag,
            required,
            takes_value,
            help,
            choices,
        } => ParamWire::Flagged {
            choices: choices.clone(),
            flag: flag.clone(),
            help: help.clone(),
            kind: "option",
            name: name.clone(),
            required: *required,
            takes_value: *takes_value,
        },
    }
}

fn argv_wire(words: &[Word]) -> Vec<WordWire> {
    words.iter().map(word_wire).collect()
}

fn params_wire(params: &[Param]) -> Vec<ParamWire> {
    params.iter().map(param_wire).collect()
}

/// A next step: one the running actor may take (`allowed`), one for another
/// kind of actor, or one only a person may take, with the line to hand them
/// (`HandOff`) or with none (`Human`). Which variant a step is decided in
/// `step_wire` only.
#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum StepWire {
    Plain {
        actor: String,
        allowed: bool,
        argv: Vec<WordWire>,
        command: String,
        effect: String,
        params: Vec<ParamWire>,
        transition: String,
    },
    Human {
        actor: String,
        allowed: bool,
        argv: Vec<WordWire>,
        command: String,
        effect: String,
        needs: &'static str,
        params: Vec<ParamWire>,
        transition: String,
    },
    HandOff {
        actor: String,
        allowed: bool,
        argv: Vec<WordWire>,
        command: String,
        effect: String,
        hand_off: String,
        needs: &'static str,
        params: Vec<ParamWire>,
        transition: String,
    },
}

/// A step as it goes on the wire.
pub fn step_wire(view: &StepView) -> StepWire {
    let StepView {
        command,
        transition,
        actor,
        effect,
        argv,
        params,
        access,
    } = view;
    let (command, transition, actor, effect) = (
        command.clone(),
        transition.clone(),
        actor.clone(),
        effect.clone(),
    );
    let (argv, params) = (argv_wire(argv), params_wire(params));
    match access {
        StepAccess::MayTake => StepWire::Plain {
            actor,
            allowed: true,
            argv,
            command,
            effect,
            params,
            transition,
        },
        StepAccess::OtherActorStep => StepWire::Plain {
            actor,
            allowed: false,
            argv,
            command,
            effect,
            params,
            transition,
        },
        StepAccess::HumanStep(handed) => handed_wire(
            handed, "human", actor, argv, command, effect, params, transition,
        ),
        StepAccess::ActorStep(ActorNeed::Named(handed)) => handed_wire(
            handed,
            "named actor",
            actor,
            argv,
            command,
            effect,
            params,
            transition,
        ),
        StepAccess::ActorStep(ActorNeed::Another(handed)) => handed_wire(
            handed,
            "another actor",
            actor,
            argv,
            command,
            effect,
            params,
            transition,
        ),
    }
}

/// A step that is not the running actor's: with the hand-off line when there is
/// one (`HandOff`), without it (`Human`); `needs` says whom it waits for.
#[allow(clippy::too_many_arguments)]
fn handed_wire(
    handed: &HandOff,
    needs: &'static str,
    actor: String,
    argv: Vec<WordWire>,
    command: String,
    effect: String,
    params: Vec<ParamWire>,
    transition: String,
) -> StepWire {
    match handed {
        HandOff::PersonLine(line) => StepWire::HandOff {
            actor,
            allowed: false,
            argv,
            command,
            effect,
            hand_off: line.clone(),
            needs,
            params,
            transition,
        },
        HandOff::NoLaunch | HandOff::NoCommand => StepWire::Human {
            actor,
            allowed: false,
            argv,
            command,
            effect,
            needs,
            params,
            transition,
        },
    }
}

/// A step as JSON: the keys a caller has always read, and `argv` and `params`.
pub fn step_json(view: &StepView) -> Value {
    serde_json::to_value(step_wire(view)).expect("a step is always JSON")
}

// What `status` prints as its data.

#[derive(Debug, Serialize)]
struct SubjectStatusWire {
    subject: String,
    state: Option<String>,
    next: Vec<StepWire>,
}

#[derive(Debug, Serialize)]
struct StatusWire {
    subjects: Vec<SubjectStatusWire>,
    new: Vec<StepWire>,
}

/// What `status` prints as its data: each subject with its state and steps,
/// and the steps that make a new subject.
pub fn status_data(subjects: &[(String, Option<String>, Vec<StepView>)], new: &[StepView]) -> Data {
    let wire = StatusWire {
        subjects: subjects
            .iter()
            .map(|(subject, state, views)| SubjectStatusWire {
                subject: subject.clone(),
                state: state.clone(),
                next: views.iter().map(step_wire).collect(),
            })
            .collect(),
        new: new.iter().map(step_wire).collect(),
    };
    data_of(&serde_json::to_value(wire).expect("a status is always JSON"))
}

// What `guide` prints as its data: an app's contract.

#[derive(Debug, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum HandOffWire {
    PersonLine { text: String },
    NoLaunch,
    NoCommand,
}

fn hand_off_wire(handed: &HandOff) -> HandOffWire {
    match handed {
        HandOff::PersonLine(text) => HandOffWire::PersonLine { text: text.clone() },
        HandOff::NoLaunch => HandOffWire::NoLaunch,
        HandOff::NoCommand => HandOffWire::NoCommand,
    }
}

#[derive(Debug, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum WhoWire {
    Open { actors: Vec<String> },
    HumanOnly { hand_off: HandOffWire },
}

fn who_wire(who: &Who) -> WhoWire {
    match who {
        Who::Open { actors } => WhoWire::Open {
            actors: actors
                .iter()
                .map(|kind| kind.as_str().to_string())
                .collect(),
        },
        Who::HumanOnly { hand_off } => WhoWire::HumanOnly {
            hand_off: hand_off_wire(hand_off),
        },
    }
}

#[derive(Debug, Serialize)]
struct TransitionWire {
    #[serde(rename = "transition")]
    name: String,
    #[serde(rename = "from")]
    from_states: Vec<String>,
    #[serde(rename = "to")]
    to_state: String,
    argv: Vec<WordWire>,
    params: Vec<ParamWire>,
    taken_by: Vec<String>,
    who: WhoWire,
}

/// A command of the app that takes no transition. `reads` is true when the
/// command says it only reads.
#[derive(Debug, Serialize)]
struct OtherWire {
    name: String,
    help: String,
    argv: Vec<WordWire>,
    params: Vec<ParamWire>,
    reads: bool,
}

fn other_wire(other: &OtherCommand) -> OtherWire {
    OtherWire {
        name: other.name.clone(),
        help: other.help.clone(),
        argv: argv_wire(&other.line.argv()),
        params: params_wire(&other.line.params),
        reads: other.reads,
    }
}

#[derive(Debug, Serialize)]
struct ActorRuleWire {
    env_var: &'static str,
    ai_form: String,
    human_form: String,
}

#[derive(Debug, Serialize)]
struct LaunchWire {
    entry: String,
    root: String,
}

/// The one place an unknown launch becomes null on the wire.
fn launch_wire(launch: &Launch) -> Option<LaunchWire> {
    match launch {
        Launch::Launched { root, .. } => Some(LaunchWire {
            entry: launch.entry().unwrap_or_default().to_string(),
            root: root.display().to_string(),
        }),
        Launch::NoLaunch => None,
    }
}

/// An app's contract as `guide` prints it. It differs from `AppContract` in
/// one way: the built-in commands that only read are not here, because the
/// guide describes the app, not the framework.
#[derive(Debug, Serialize)]
struct ContractWire {
    package: String,
    summary: String,
    states: Vec<String>,
    transitions: Vec<TransitionWire>,
    others: Vec<OtherWire>,
    actor: ActorRuleWire,
    launch: Option<LaunchWire>,
}

/// An app's contract as data: what `guide` prints.
pub fn contract_data(contract: &AppContract) -> Data {
    let wire = ContractWire {
        package: contract.package.clone(),
        summary: contract.summary.clone(),
        states: contract.states.clone(),
        transitions: contract
            .transitions
            .iter()
            .map(|entry| TransitionWire {
                name: entry.name.clone(),
                from_states: entry.from_states.clone(),
                to_state: entry.to_state.clone(),
                argv: argv_wire(&entry.line.argv()),
                params: params_wire(&entry.line.params),
                taken_by: entry.taken_by.clone(),
                who: who_wire(&entry.who),
            })
            .collect(),
        others: contract.others.iter().map(other_wire).collect(),
        actor: ActorRuleWire {
            env_var: contract.actor.env_var,
            ai_form: contract.actor.ai_form.clone(),
            human_form: contract.actor.human_form.clone(),
        },
        launch: launch_wire(&contract.launch),
    };
    data_of(&serde_json::to_value(wire).expect("a contract is always JSON"))
}

// The envelope itself.

#[derive(Debug, Serialize)]
pub struct StateWire {
    #[serde(rename = "from")]
    from_state: Option<String>,
    subject: String,
    #[serde(rename = "to")]
    to_state: String,
}

#[derive(Debug, Serialize)]
pub struct ErrorWire {
    what: String,
    why: String,
    fix: String,
    dont: Vec<String>,
}

/// The one object a run prints.
#[derive(Debug, Serialize)]
pub struct EnvelopeWire {
    actor: String,
    command: String,
    data: Value,
    error: Option<ErrorWire>,
    next: Vec<StepWire>,
    record: Option<u64>,
    state: Option<StateWire>,
    status: &'static str,
    text: String,
}

fn scalar_json(scalar: &Scalar) -> Value {
    match scalar {
        Scalar::Str(text) => Value::String(text.clone()),
        Scalar::Int(number) => Value::from(*number),
        Scalar::Float(number) => {
            serde_json::Number::from_f64(*number).map_or(Value::Null, Value::Number)
        }
        Scalar::Bool(flag) => Value::Bool(*flag),
    }
}

/// Command data as a JSON object; its keys are sorted.
pub fn data_json(data: &Data) -> Value {
    let map: Map<String, Value> = data
        .pairs()
        .iter()
        .map(|(name, value)| (name.clone(), value_json(value)))
        .collect();
    Value::Object(map)
}

fn value_json(value: &DataValue) -> Value {
    match value {
        DataValue::Null => Value::Null,
        DataValue::Scalar(scalar) => scalar_json(scalar),
        DataValue::List(items) => Value::Array(items.iter().map(value_json).collect()),
        DataValue::Map(data) => data_json(data),
    }
}

/// The value of command data that a JSON value holds.
pub fn data_value(value: &Value) -> DataValue {
    match value {
        Value::Null => DataValue::Null,
        Value::Bool(flag) => DataValue::Scalar(Scalar::Bool(*flag)),
        Value::Number(number) => match number.as_i64() {
            Some(int) => DataValue::Scalar(Scalar::Int(int)),
            None => DataValue::Scalar(Scalar::Float(number.as_f64().unwrap_or(f64::NAN))),
        },
        Value::String(text) => DataValue::Scalar(Scalar::Str(text.clone())),
        Value::Array(items) => DataValue::List(items.iter().map(data_value).collect()),
        Value::Object(map) => DataValue::Map(data_from(map)),
    }
}

fn data_from(map: &Map<String, Value>) -> Data {
    Data::of(
        map.iter()
            .map(|(name, item)| (name.clone(), data_value(item))),
    )
}

/// The command data a JSON object holds: the way a command whose data was made
/// as JSON (a wire, a stored record) hands it to a run. Anything but an object
/// holds no data.
pub fn data_of(value: &Value) -> Data {
    match value {
        Value::Object(map) => data_from(map),
        _ => Data::default(),
    }
}

fn state_wire(change: &StateChange) -> StateWire {
    StateWire {
        from_state: change.from().map(str::to_string),
        subject: change.subject().to_string(),
        to_state: change.to().to_string(),
    }
}

fn error_wire(error: &ErrorInfo) -> ErrorWire {
    ErrorWire {
        what: error.what().to_string(),
        why: error.why().to_string(),
        fix: error.fix().to_string(),
        dont: error.dont().to_vec(),
    }
}

/// The envelope of an outcome. A kind of result that has no text, data, state
/// change or error writes its empty value (`""`, `{}`, `null`), so the
/// envelope keeps one form whatever the result.
pub fn to_wire(outcome: &Outcome, specs: &[CommandSpec], launch: &Launch) -> EnvelopeWire {
    let empty = || Value::Object(Map::new());
    let (text, data, state, error) = match outcome.result() {
        RunResult::Ok(done) => (done.text().to_string(), data_json(done.data()), None, None),
        RunResult::Applied(applied) => (
            applied.text().to_string(),
            data_json(applied.data()),
            Some(state_wire(applied.state())),
            None,
        ),
        RunResult::Failed(failed) => (
            failed.text().to_string(),
            data_json(failed.data()),
            None,
            Some(error_wire(failed.error())),
        ),
        RunResult::Refused(refused) => (
            String::new(),
            empty(),
            None,
            Some(error_wire(refused.error())),
        ),
        RunResult::Unusable(error) => (String::new(), empty(), None, Some(error_wire(error))),
    };
    EnvelopeWire {
        actor: outcome.actor().to_string(),
        command: outcome.command().to_string(),
        data,
        error,
        next: outcome
            .next()
            .iter()
            .map(|step| step_wire(&step_view(step, specs, launch)))
            .collect(),
        record: outcome.record(),
        state,
        status: outcome.result().status().as_str(),
        text,
    }
}

/// The envelope as a JSON value; its objects keep their keys sorted.
pub fn to_json(wire: &EnvelopeWire) -> Value {
    serde_json::to_value(wire).expect("an envelope is always JSON")
}

/// R9: the envelope as one deterministic JSON object on one line: keys sorted,
/// no spaces, non-ASCII text as it is.
pub fn dumps(wire: &EnvelopeWire) -> String {
    // A `Value` keeps its keys in order, which sorts every object in it.
    to_json(wire).to_string()
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::apps::plan;
    use crate::domain::actor::{Actor, ActorKind};
    use crate::domain::machine::next_steps;

    fn views(state: Option<&str>, actor: &str, launch: &Launch) -> Vec<StepView> {
        let app = plan::app().unwrap();
        let actor = Actor::parse(actor).unwrap();
        next_steps(app.machine(), state, &actor, Some("P-1"), &[])
            .iter()
            .map(|step| step_view(step, &app.specs(), launch))
            .collect()
    }

    #[test]
    fn a_human_step_carries_its_hand_off_line_only_when_there_is_one() {
        let launch = Launch::Launched {
            program: vec!["/bin/plan".to_string()],
            root: "/root".into(),
        };
        let with_line = step_json(&views(Some("proposed"), "ai:bot", &launch)[0]);
        assert_eq!(with_line["needs"], "human");
        assert_eq!(
            with_line["hand_off"],
            "cd /root && AGENTAPP_ACTOR=human:\"<name>\" /bin/plan approve P-1 --reason \"<reason>\""
        );
        let without = step_json(&views(Some("proposed"), "ai:bot", &Launch::NoLaunch)[0]);
        assert_eq!(without["needs"], "human");
        assert!(without.get("hand_off").is_none());
    }

    #[test]
    fn a_step_that_needs_an_actor_goes_on_the_wire_with_who_it_needs() {
        let app = plan::app().unwrap();
        let launch = Launch::Launched {
            program: vec!["/bin/plan".to_string()],
            root: "/root".into(),
        };
        let bot = Actor::parse("ai:bot").unwrap();
        let step_of = |who: Handover, launch: &Launch| {
            let verdict = Verdict::NeedsActor {
                why: "why".to_string(),
                who,
            };
            let step = NextStep::new(
                "approve",
                Some("P-1"),
                vec![ActorKind::Ai],
                "proposed -> approved",
                verdict,
            );
            step_json(&step_view(&step, &app.specs(), launch))
        };
        let named = step_of(
            Handover::Named(Actor::parse("ai:reviewer").unwrap()),
            &launch,
        );
        assert_eq!(named["needs"], "named actor");
        assert_eq!(named["allowed"], false);
        assert_eq!(
            named["hand_off"],
            "cd /root && AGENTAPP_ACTOR=ai:reviewer /bin/plan approve P-1 --reason \"<reason>\""
        );
        let another = step_of(Handover::OtherThan(bot.clone()), &launch);
        assert_eq!(another["needs"], "another actor");
        assert_eq!(
            another["hand_off"],
            "cd /root && AGENTAPP_ACTOR=\"<actor other than ai:bot>\" /bin/plan approve P-1 --reason \"<reason>\""
        );
        let unlaunched = step_of(Handover::OtherThan(bot), &Launch::NoLaunch);
        assert_eq!(unlaunched["needs"], "another actor");
        assert!(unlaunched.get("hand_off").is_none());
    }

    #[test]
    fn a_step_the_actor_may_take_has_neither_needs_nor_hand_off() {
        let step = step_json(&views(Some("proposed"), "human:alice", &Launch::NoLaunch)[0]);
        assert_eq!(step["allowed"], true);
        assert!(step.get("needs").is_none());
        assert!(step.get("hand_off").is_none());
    }

    #[test]
    fn json_data_reads_back_as_the_same_json() {
        let value = json!({"a": null, "b": [1, 2.5, "x", {"c": true}], "d": {}});
        assert_eq!(value_json(&DataValue::Map(data_of(&value))), value);
        assert_eq!(data_of(&json!([1])), Data::default());
    }
}
