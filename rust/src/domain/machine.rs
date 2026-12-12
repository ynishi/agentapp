//! Machine: the states and transitions an app declares, and the one judgement of who may take which.

use anyhow::{Result, bail};

use crate::domain::actor::{Actor, ActorKind, human_only};
use crate::domain::outcome::NextStep;
use crate::domain::verdict::{Handover, Verdict};

/// Who approves a transition, beyond the kind of actor its `actors` allow.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Approver {
    /// Any actor of an allowed kind (the default).
    Kind,
    /// Only this actor, written as `ai:reviewer`.
    Named(&'static str),
    /// Any allowed actor but the one who last took the named transition on the subject.
    OtherThan(&'static str),
}

/// One transition of a machine. Empty `from` means the transition creates a new subject.
///
/// `keeps` names the values the transition's record keeps: the dests of the
/// arguments of every command tied to it. `Rule::new` does not check anything;
/// `Machine::new` checks every rule it is given.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Rule {
    name: &'static str,
    from: &'static [&'static str],
    to: &'static str,
    actors: &'static [ActorKind],
    keeps: &'static [&'static str],
    approver: Approver,
}

impl Rule {
    pub const fn new(
        name: &'static str,
        from: &'static [&'static str],
        to: &'static str,
        actors: &'static [ActorKind],
        keeps: &'static [&'static str],
    ) -> Rule {
        Rule {
            name,
            from,
            to,
            actors,
            keeps,
            approver: Approver::Kind,
        }
    }

    /// The rule with its approver set; `Machine::new` checks it.
    pub const fn approved_by(self, approver: Approver) -> Rule {
        Rule {
            name: self.name,
            from: self.from,
            to: self.to,
            actors: self.actors,
            keeps: self.keeps,
            approver,
        }
    }

    pub fn approver(&self) -> Approver {
        self.approver
    }

    pub fn name(&self) -> &'static str {
        self.name
    }

    pub fn from_states(&self) -> &'static [&'static str] {
        self.from
    }

    pub fn to_state(&self) -> &'static str {
        self.to
    }

    pub fn actors(&self) -> &'static [ActorKind] {
        self.actors
    }

    pub fn keeps(&self) -> &'static [&'static str] {
        self.keeps
    }

    pub fn creates(&self) -> bool {
        self.from.is_empty()
    }

    /// Only a person may take it: the decision the record must show was a human's.
    pub fn human_only(&self) -> bool {
        human_only(self.actors)
    }
}

/// How a creating run that is given no id gets one.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Ids {
    /// A new subject gets `<prefix>-<n>`, decided by `fold::next_id`.
    Numbered(&'static str),
    /// The framework never gives a new subject an id: the caller always gives it.
    GivenIds,
}

/// A checked machine. Built only by `Machine::new`.
#[derive(Debug)]
pub struct Machine {
    states: &'static [&'static str],
    rules: &'static [Rule],
    ids: Ids,
}

impl Machine {
    /// Refuses a repeated state or transition name, a repeated keep, an empty
    /// id prefix, a rule that names a state the table does not have, a named
    /// approver that is not an actor of an allowed kind and an approver that
    /// names a transition the table does not have.
    pub fn new(
        states: &'static [&'static str],
        rules: &'static [Rule],
        ids: Ids,
    ) -> Result<Machine> {
        if let Ids::Numbered("") = ids {
            bail!("Numbered needs a non-empty prefix, such as Numbered(\"P\")");
        }
        for (index, state) in states.iter().enumerate() {
            if states[..index].contains(state) {
                bail!("a machine names each state once; named twice: {state:?}");
            }
        }
        for (index, rule) in rules.iter().enumerate() {
            // `find` returns the first of a name, so a second one would be read by nothing.
            if rules[..index].iter().any(|other| other.name == rule.name) {
                bail!(
                    "a machine names each transition once; named twice: {:?}",
                    rule.name
                );
            }
            for (at, kept) in rule.keeps.iter().enumerate() {
                if rule.keeps[..at].contains(kept) {
                    bail!("keeps of {:?} names a value twice: {kept:?}", rule.name);
                }
            }
            for state in rule.from.iter().chain(std::iter::once(&rule.to)) {
                if !states.contains(state) {
                    bail!(
                        "transition {:?} names the state {state:?}, which is not declared",
                        rule.name
                    );
                }
            }
            match rule.approver {
                Approver::Kind => {}
                Approver::Named(text) => {
                    let Ok(named) = Actor::parse(text) else {
                        bail!(
                            "approver of {:?} must look like 'ai:<name>' or 'human:<name>', got {text:?}",
                            rule.name
                        );
                    };
                    if !rule.actors.contains(&named.kind()) {
                        bail!(
                            "approver {text:?} of {:?} is not of a kind the transition allows",
                            rule.name
                        );
                    }
                }
                Approver::OtherThan(other) => {
                    if !rules.iter().any(|candidate| candidate.name == other) {
                        bail!(
                            "approver of {:?} names the transition {other:?}, which is not declared",
                            rule.name
                        );
                    }
                }
            }
        }
        Ok(Machine { states, rules, ids })
    }

    pub fn states(&self) -> &'static [&'static str] {
        self.states
    }

    pub fn rules(&self) -> &'static [Rule] {
        self.rules
    }

    pub fn ids(&self) -> Ids {
        self.ids
    }

    pub fn find(&self, name: &str) -> Option<&Rule> {
        self.rules.iter().find(|rule| rule.name == name)
    }
}

fn state_fits(rule: &Rule, state: Option<&str>) -> bool {
    if rule.creates() {
        return state.is_none();
    }
    state.is_some_and(|state| rule.from.iter().any(|from| *from == state))
}

fn repr(state: Option<&str>) -> String {
    match state {
        None => "None".to_string(),
        Some(state) => format!("'{state}'"),
    }
}

/// Who took which transition on a subject: one applied step of its history.
/// Built by `fold::taken`, oldest first. `actor` is `None` when the record's
/// actor does not read as one: the step stays in the history, so an approver
/// that depends on who took it refuses rather than forgets it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Taken {
    transition: String,
    actor: Option<Actor>,
}

impl Taken {
    pub fn new(transition: impl Into<String>, actor: Actor) -> Taken {
        Taken {
            transition: transition.into(),
            actor: Some(actor),
        }
    }

    /// A step whose record names an actor that does not read.
    pub fn unreadable(transition: impl Into<String>) -> Taken {
        Taken {
            transition: transition.into(),
            actor: None,
        }
    }

    pub fn transition(&self) -> &str {
        &self.transition
    }

    pub fn actor(&self) -> Option<&Actor> {
        self.actor.as_ref()
    }
}

/// R1: the one place that decides whether `actor` may take `rule` from `state`.
///
/// Allow only if the state fits the rule, the actor kind may and the rule's
/// approver accepts the actor, in that order. "Only a person may" is
/// `human_only`, the same answer the rule gives. `taken` is the subject's
/// history, oldest first (empty for a subject that does not exist yet).
pub fn judge(rule: &Rule, state: Option<&str>, actor: &Actor, taken: &[Taken]) -> Verdict {
    if !state_fits(rule, state) {
        let wanted = if rule.creates() {
            "a new subject".to_string()
        } else {
            rule.from.join(" or ")
        };
        return Verdict::StateDiffers(format!("state is {}, needs {wanted}", repr(state)));
    }
    if rule.actors.contains(&actor.kind()) {
        return approval(rule, actor, taken);
    }
    if rule.human_only() {
        return Verdict::NeedsHuman(format!("'{}' needs a human decision", rule.name));
    }
    let mut kinds: Vec<&str> = rule.actors.iter().map(|kind| kind.as_str()).collect();
    kinds.sort_unstable();
    kinds.dedup();
    let kinds = if kinds.is_empty() {
        "no actor".to_string()
    } else {
        kinds.join(" or ")
    };
    Verdict::NotForActor(format!(
        "'{}' is for {kinds}, not {}",
        rule.name,
        actor.kind().as_str()
    ))
}

/// The rule's approver on an actor whose kind the rule allows.
fn approval(rule: &Rule, actor: &Actor, taken: &[Taken]) -> Verdict {
    match rule.approver {
        Approver::Kind => Verdict::Allowed,
        Approver::Named(text) => match Actor::parse(text) {
            Ok(named) if named == *actor => Verdict::Allowed,
            Ok(named) => Verdict::NeedsActor {
                why: format!("'{}' needs {named}", rule.name),
                who: Handover::Named(named),
            },
            Err(_) => Verdict::NotForActor(format!(
                "'{}' names an approver that is not an actor: {text:?}",
                rule.name
            )),
        },
        Approver::OtherThan(other) => {
            match taken.iter().rev().find(|step| step.transition == other) {
                None => Verdict::Allowed,
                Some(Taken { actor: None, .. }) => Verdict::NotForActor(format!(
                    "'{}' needs an actor other than the one who took '{other}', and the ledger does not say who that was",
                    rule.name
                )),
                Some(Taken {
                    actor: Some(taker), ..
                }) if taker == actor => Verdict::NeedsActor {
                    why: format!(
                        "'{}' needs an actor other than {actor}, who took '{other}'",
                        rule.name
                    ),
                    who: Handover::OtherThan(taker.clone()),
                },
                Some(_) => Verdict::Allowed,
            }
        }
    }
}

/// R3: the rules out of `state`, each with its verdict for `actor`.
///
/// Rules whose from-states do not include `state` are left out unless
/// `include_unreachable` is set (then they carry `StateDiffers`).
pub fn allowed<'a>(
    machine: &'a Machine,
    state: Option<&str>,
    actor: &Actor,
    taken: &[Taken],
    include_unreachable: bool,
) -> Vec<(&'a Rule, Verdict)> {
    let mut result = Vec::new();
    for rule in machine.rules {
        let verdict = judge(rule, state, actor, taken);
        if matches!(verdict, Verdict::StateDiffers(_)) && !include_unreachable {
            continue;
        }
        result.push((rule, verdict));
    }
    result
}

/// The states and the transitions in the order work meets them: the
/// transitions that create a subject first, then each state's outgoing
/// transitions in turn, then whatever cannot be reached. Ties keep the order of
/// the declaration.
pub fn work_order(machine: &Machine) -> (Vec<&'static str>, Vec<&'static Rule>) {
    let mut states: Vec<&'static str> = Vec::new();
    let mut ordered: Vec<&'static Rule> =
        machine.rules.iter().filter(|rule| rule.creates()).collect();
    let mut queue: std::collections::VecDeque<&'static str> =
        ordered.iter().map(|rule| rule.to).collect();
    while let Some(state) = queue.pop_front() {
        if states.contains(&state) {
            continue;
        }
        states.push(state);
        for rule in machine.rules {
            if rule.from.contains(&state) && !ordered.iter().any(|taken| taken.name == rule.name) {
                ordered.push(rule);
                queue.push_back(rule.to);
            }
        }
    }
    for rule in machine.rules {
        if !ordered.iter().any(|taken| taken.name == rule.name) {
            ordered.push(rule);
        }
    }
    for state in machine.states {
        if !states.contains(state) {
            states.push(state);
        }
    }
    (states, ordered)
}

/// The subject a run acts on, and its state.
///
/// `state` is the subject's state folded from the ledger before the command
/// ran (`None` while it has none). A run that applies no transition leaves it
/// as it was, so for such a run it is also the state after.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AtSubject {
    subject: String,
    state: Option<String>,
}

impl AtSubject {
    pub fn new(subject: impl Into<String>, state: Option<&str>) -> AtSubject {
        AtSubject {
            subject: subject.into(),
            state: state.map(str::to_string),
        }
    }

    pub fn subject(&self) -> &str {
        &self.subject
    }

    pub fn state(&self) -> Option<&str> {
        self.state.as_deref()
    }
}

/// R10: the next steps from `state`, derived by R3 and never written per command.
///
/// `subject` is the subject the steps are for (`None` when they create one);
/// `taken` is its history. Each step carries the subject and its verdict for
/// `actor`. A rule the state does not
/// fit is not a step. The verdicts are `judge`'s, through `allowed`.
pub fn next_steps(
    machine: &Machine,
    state: Option<&str>,
    actor: &Actor,
    subject: Option<&str>,
    taken: &[Taken],
) -> Vec<NextStep> {
    allowed(machine, state, actor, taken, false)
        .into_iter()
        .filter_map(|(rule, verdict)| match verdict {
            Verdict::StateDiffers(_) => None,
            verdict => {
                let mut actors = rule.actors().to_vec();
                actors.sort();
                Some(NextStep::new(
                    rule.name(),
                    subject,
                    actors,
                    format!("{} -> {}", state.unwrap_or("none"), rule.to_state()),
                    verdict,
                ))
            }
        })
        .collect()
}

/// Declare an app's machine once: the names of its states and transitions are
/// written here and nowhere else.
///
/// It makes `enum State` and `enum Transition` (each with `as_str`, `parse`
/// and `ALL`; a transition also has `rule`) and `fn machine()`, which checks
/// the declaration through `Machine::new` the first time it is called and
/// panics with the reason if the declaration is invalid.
///
/// A name in `keeps` is a `&'static str` expression: a literal, or a constant
/// the app declares beside the machine so that its readers use the same name.
///
/// An optional `approver` clause (after `by`, before `keeps`) narrows who may
/// take a transition: `approver Named("ai:reviewer")` or
/// `approver OtherThan(Propose)` (a transition of the same machine).
///
/// ```ignore
/// agentapp::machine! {
///     states { Draft = "draft", Proposed = "proposed", Approved = "approved" }
///     ids: Numbered("P");
///     transitions {
///         New = "new": [] -> Draft, by [Ai, Human], keeps ["title"];
///         Propose = "propose": [Draft] -> Proposed, by [Ai, Human];
///         Approve = "approve": [Proposed] -> Approved, by [Ai, Human], approver OtherThan(Propose);
///     }
/// }
/// ```
#[macro_export]
macro_rules! machine {
    (
        states { $( $state:ident = $sname:literal ),+ $(,)? }
        ids: $ids:ident $( ( $prefix:literal ) )? ;
        transitions {
            $(
                $tr:ident = $tname:literal : [ $( $from:ident ),* ] -> $to:ident ,
                by [ $( $actor:ident ),* ]
                $( , approver $akind:ident ( $aarg:tt ) )?
                $( , keeps [ $( $keep:expr ),* ] )?
                ;
            )+
        }
    ) => {
        #[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
        pub enum State {
            $( $state ),+
        }

        impl State {
            #[allow(dead_code)]
            pub const ALL: &'static [State] = &[ $( State::$state ),+ ];

            pub const fn as_str(self) -> &'static str {
                match self {
                    $( State::$state => $sname ),+
                }
            }

            pub fn parse(text: &str) -> Option<State> {
                match text {
                    $( $sname => Some(State::$state), )+
                    _ => None,
                }
            }
        }

        #[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
        pub enum Transition {
            $( $tr ),+
        }

        impl Transition {
            #[allow(dead_code)]
            pub const ALL: &'static [Transition] = &[ $( Transition::$tr ),+ ];

            pub const fn as_str(self) -> &'static str {
                match self {
                    $( Transition::$tr => $tname ),+
                }
            }

            pub fn parse(text: &str) -> Option<Transition> {
                match text {
                    $( $tname => Some(Transition::$tr), )+
                    _ => None,
                }
            }

            /// The rule of this transition, read through `machine()`, so a
            /// declaration that fails its checks stops before any rule is used.
            /// The rules are written in the order of the variants.
            pub fn rule(self) -> &'static $crate::domain::machine::Rule {
                &machine().rules()[self as usize]
            }
        }

        const STATES: &[&str] = &[ $( $sname ),+ ];

        const RULES: &[$crate::domain::machine::Rule] = &[
            $(
                $crate::domain::machine::Rule::new(
                    $tname,
                    &[ $( State::$from.as_str() ),* ],
                    State::$to.as_str(),
                    &[ $( $crate::domain::actor::ActorKind::$actor ),* ],
                    &[ $( $( $keep ),* )? ],
                )
                $( .approved_by($crate::__machine_approver!($akind $aarg)) )?
            ),+
        ];

        const IDS: $crate::domain::machine::Ids =
            $crate::domain::machine::Ids::$ids $( ( $prefix ) )?;

        /// The checked machine, built once; an invalid declaration panics here.
        pub fn machine() -> &'static $crate::domain::machine::Machine {
            static MACHINE: ::std::sync::LazyLock<$crate::domain::machine::Machine> =
                ::std::sync::LazyLock::new(|| {
                    match $crate::domain::machine::Machine::new(STATES, RULES, IDS) {
                        Ok(machine) => machine,
                        Err(error) => panic!("invalid machine declaration: {error:#}"),
                    }
                });
            &MACHINE
        }
    };
}

/// The approver of one `approver` clause of `machine!`: not for callers.
#[doc(hidden)]
#[macro_export]
macro_rules! __machine_approver {
    (Named $name:literal) => {
        $crate::domain::machine::Approver::Named($name)
    };
    (OtherThan $transition:ident) => {
        $crate::domain::machine::Approver::OtherThan(Transition::$transition.as_str())
    };
}

#[cfg(test)]
mod tests {
    use super::*;

    #[allow(dead_code)]
    mod reviewed {
        crate::machine! {
            states { Draft = "draft", Proposed = "proposed", Approved = "approved" }
            ids: Numbered("P");
            transitions {
                New = "new": [] -> Draft, by [Ai, Human];
                Propose = "propose": [Draft] -> Proposed, by [Ai, Human];
                Approve = "approve": [Proposed] -> Approved, by [Ai, Human], approver OtherThan(Propose);
            }
        }
    }

    #[allow(dead_code)]
    mod named {
        crate::machine! {
            states { Draft = "draft", Proposed = "proposed", Approved = "approved" }
            ids: Numbered("P");
            transitions {
                New = "new": [] -> Draft, by [Ai, Human];
                Propose = "propose": [Draft] -> Proposed, by [Ai, Human];
                Approve = "approve": [Proposed] -> Approved, by [Ai, Human], approver Named("ai:reviewer");
            }
        }
    }

    mod plan {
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
    }

    fn ai() -> Actor {
        Actor::parse("ai:bot").unwrap()
    }

    fn human() -> Actor {
        Actor::parse("human:alice").unwrap()
    }

    #[test]
    fn the_plan_machine_loads() {
        let machine = plan::machine();
        assert_eq!(machine.states().len(), 5);
        assert_eq!(machine.rules().len(), 6);
        assert_eq!(machine.ids(), Ids::Numbered("P"));
        let new = machine.find("new").unwrap();
        assert!(new.creates());
        assert_eq!(new.keeps(), &["title"]);
        assert_eq!(plan::Transition::Approve.rule().name(), "approve");
        assert!(plan::Transition::Approve.rule().human_only());
        assert_eq!(
            plan::Transition::parse("reject"),
            Some(plan::Transition::Reject)
        );
        assert_eq!(plan::State::parse("nope"), None);
        assert_eq!(
            plan::Transition::Reject.rule().to_state(),
            plan::State::Draft.as_str()
        );
        for transition in plan::Transition::ALL {
            assert_eq!(machine.find(transition.as_str()), Some(transition.rule()));
        }
    }

    #[test]
    fn judge_allows_a_fitting_state_and_actor() {
        let rule = plan::Transition::Propose.rule();
        assert_eq!(judge(rule, Some("draft"), &ai(), &[]), Verdict::Allowed);
    }

    #[test]
    fn judge_says_state_differs() {
        let propose = plan::Transition::Propose.rule();
        assert_eq!(
            judge(propose, None, &ai(), &[]),
            Verdict::StateDiffers("state is None, needs draft".to_string())
        );
        assert_eq!(
            judge(propose, Some("done"), &ai(), &[]),
            Verdict::StateDiffers("state is 'done', needs draft".to_string())
        );
        assert_eq!(
            judge(plan::Transition::New.rule(), Some("draft"), &ai(), &[]),
            Verdict::StateDiffers("state is 'draft', needs a new subject".to_string())
        );
    }

    #[test]
    fn judge_says_needs_human() {
        let approve = plan::Transition::Approve.rule();
        assert_eq!(
            judge(approve, Some("proposed"), &ai(), &[]),
            Verdict::NeedsHuman("'approve' needs a human decision".to_string())
        );
        assert_eq!(
            judge(approve, Some("proposed"), &human(), &[]),
            Verdict::Allowed
        );
    }

    #[test]
    fn judge_says_not_for_actor() {
        const AI_ONLY: Rule = Rule::new("scan", &[], "draft", &[ActorKind::Ai], &[]);
        assert_eq!(
            judge(&AI_ONLY, None, &human(), &[]),
            Verdict::NotForActor("'scan' is for ai, not human".to_string())
        );
    }

    #[test]
    fn judge_other_than_refuses_the_actor_who_took_the_named_transition() {
        let approve = reviewed::Transition::Approve.rule();
        assert_eq!(approve.approver(), Approver::OtherThan("propose"));
        let proposed_by_bot = [Taken::new("propose", ai())];
        assert_eq!(
            judge(approve, Some("proposed"), &ai(), &proposed_by_bot),
            Verdict::NeedsActor {
                why: "'approve' needs an actor other than ai:bot, who took 'propose'".to_string(),
                who: Handover::OtherThan(ai()),
            }
        );
        let other_ai = Actor::parse("ai:other").unwrap();
        assert_eq!(
            judge(approve, Some("proposed"), &other_ai, &proposed_by_bot),
            Verdict::Allowed
        );
        // Never taken: nobody is excluded.
        assert_eq!(
            judge(approve, Some("proposed"), &ai(), &[]),
            Verdict::Allowed
        );
        // The last one to take it counts.
        let retaken = [
            Taken::new("propose", ai()),
            Taken::new("propose", other_ai.clone()),
        ];
        assert_eq!(
            judge(approve, Some("proposed"), &ai(), &retaken),
            Verdict::Allowed
        );
        // Who took it cannot be read: refused for everyone, never let through.
        let unknown = [Taken::unreadable("propose")];
        assert!(matches!(
            judge(approve, Some("proposed"), &other_ai, &unknown),
            Verdict::NotForActor(_)
        ));
    }

    #[test]
    fn judge_named_allows_only_that_actor() {
        let approve = named::Transition::Approve.rule();
        let reviewer = Actor::parse("ai:reviewer").unwrap();
        assert_eq!(
            judge(approve, Some("proposed"), &ai(), &[]),
            Verdict::NeedsActor {
                why: "'approve' needs ai:reviewer".to_string(),
                who: Handover::Named(reviewer.clone()),
            }
        );
        assert_eq!(
            judge(approve, Some("proposed"), &reviewer, &[]),
            Verdict::Allowed
        );
    }

    #[test]
    fn machine_new_checks_the_approver() {
        const STATES: &[&str] = &["draft", "proposed"];
        const BOGUS: &[Rule] = &[
            Rule::new("go", &["draft"], "proposed", &[ActorKind::Ai], &[])
                .approved_by(Approver::Named("bogus")),
        ];
        const WRONG_KIND: &[Rule] =
            &[
                Rule::new("go", &["draft"], "proposed", &[ActorKind::Ai], &[])
                    .approved_by(Approver::Named("human:x")),
            ];
        const NO_SUCH: &[Rule] = &[
            Rule::new("go", &["draft"], "proposed", &[ActorKind::Ai], &[])
                .approved_by(Approver::OtherThan("nope")),
        ];
        for rules in [BOGUS, WRONG_KIND, NO_SUCH] {
            assert!(Machine::new(STATES, rules, Ids::GivenIds).is_err());
        }
        let message = Machine::new(STATES, NO_SUCH, Ids::GivenIds)
            .unwrap_err()
            .to_string();
        assert!(message.contains("\"nope\""));
    }

    #[test]
    fn allowed_lists_the_reachable_rules() {
        let machine = plan::machine();
        let reachable = allowed(machine, Some("proposed"), &ai(), &[], false);
        let names: Vec<&str> = reachable.iter().map(|(rule, _)| rule.name()).collect();
        assert_eq!(names, ["approve", "reject"]);
        assert!(matches!(reachable[0].1, Verdict::NeedsHuman(_)));
        assert_eq!(
            allowed(machine, Some("proposed"), &ai(), &[], true).len(),
            6
        );
    }

    #[test]
    fn next_steps_list_each_reachable_rule_with_its_verdict() {
        let machine = plan::machine();
        let steps = next_steps(machine, Some("proposed"), &ai(), Some("P-1"), &[]);
        let names: Vec<&str> = steps.iter().map(NextStep::transition).collect();
        assert_eq!(names, ["approve", "reject"]);
        assert_eq!(steps[0].subject(), Some("P-1"));
        assert_eq!(steps[0].actors(), [ActorKind::Human]);
        assert_eq!(steps[0].effect(), "proposed -> approved");
        assert_eq!(
            steps[0].verdict(),
            &Verdict::NeedsHuman("'approve' needs a human decision".to_string())
        );
        let for_human = next_steps(machine, Some("proposed"), &human(), Some("P-1"), &[]);
        assert_eq!(for_human[0].verdict(), &Verdict::Allowed);
    }

    #[test]
    fn next_steps_from_no_state_are_the_creating_rules() {
        let steps = next_steps(plan::machine(), None, &ai(), None, &[]);
        assert_eq!(steps.len(), 1);
        assert_eq!(steps[0].transition(), "new");
        assert_eq!(steps[0].subject(), None);
        assert_eq!(steps[0].actors(), [ActorKind::Ai, ActorKind::Human]);
        assert_eq!(steps[0].effect(), "none -> draft");
    }

    #[test]
    fn work_order_follows_the_work_and_ends_with_what_cannot_be_reached() {
        let (states, rules) = work_order(plan::machine());
        assert_eq!(states, ["draft", "proposed", "approved", "doing", "done"]);
        let names: Vec<&str> = rules.iter().map(|rule| rule.name()).collect();
        assert_eq!(
            names,
            ["new", "propose", "approve", "reject", "start", "done"]
        );

        const STATES: &[&str] = &["a", "b", "c", "orphan"];
        const RULES: &[Rule] = &[
            Rule::new("late", &["b"], "c", &[ActorKind::Ai], &[]),
            Rule::new("make", &[], "a", &[ActorKind::Ai], &[]),
            Rule::new("step", &["a"], "b", &[ActorKind::Ai], &[]),
            Rule::new("stray", &["orphan"], "a", &[ActorKind::Ai], &[]),
        ];
        let machine = Machine::new(STATES, RULES, Ids::GivenIds).unwrap();
        let (states, rules) = work_order(&machine);
        assert_eq!(states, ["a", "b", "c", "orphan"]);
        let names: Vec<&str> = rules.iter().map(|rule| rule.name()).collect();
        assert_eq!(names, ["make", "step", "late", "stray"]);
    }

    #[test]
    fn machine_new_refuses_a_duplicated_transition_name() {
        const STATES: &[&str] = &["draft", "proposed"];
        const RULES: &[Rule] = &[
            Rule::new("go", &["draft"], "proposed", &[ActorKind::Ai], &[]),
            Rule::new("go", &["proposed"], "draft", &[ActorKind::Ai], &[]),
        ];
        let error = Machine::new(STATES, RULES, Ids::GivenIds).unwrap_err();
        assert!(error.to_string().contains("named twice"));
    }
}
