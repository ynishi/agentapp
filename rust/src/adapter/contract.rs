//! The form of a command: the words that run it and the arguments it takes,
//! and the contract of an app that is made of them.
//!
//! A next step names a transition; what a caller has to type to take it depends
//! on the command the app ties to that transition, and that is read off the
//! command's `CommandSpec`. `command_line` is the one place that does this, so a
//! caller (the envelope, a guide) gets the full argument list and which parts it
//! must fill in, and never parses a command string again. `hand_off_line` is
//! the one place that decides whether a line can be handed to a person.
//!
//! A word is one of three things, because each is handled differently by a
//! caller: a `Literal` (text to type as it is), a `Slot` (a value the caller
//! must supply, named by the argument it fills) and a `SubjectWord` (the id of
//! the subject the step acts on, which is already known).
//!
//! `AppContract` is the one typed description of what an app offers: its
//! states, its transitions (each with the command that takes it and who may),
//! its other commands and the rule for naming the actor. `app_contract` is its
//! only builder; `guide` reads it and never looks at the machine and the
//! commands again.

use std::path::{Path, PathBuf};

use clap::Command as ClapCommand;

use crate::app::ports::ACTOR_VAR;
use crate::domain::actor::{ActorKind, human_only};
use crate::domain::machine::{Machine, Rule, work_order};
use crate::domain::outcome::ErrorInfo;
use crate::domain::verdict::Handover;

/// The name of the slot a person fills with their own name in a hand-off line.
pub const HUMAN_NAME: &str = "name";

/// What a command does to the machine: nothing, create a subject, or move one.
/// The transition is the machine's own rule.
#[derive(Clone, Copy, Debug)]
pub enum Role {
    /// It takes no transition.
    Plain,
    /// It takes no transition and says it only reads. It runs as `Plain` does;
    /// the declaration is for the guide and the emitted hooks.
    Reads,
    /// It takes a creating transition; the run decides the new subject's id.
    Creates(&'static Rule),
    /// It takes a transition of the subject the argument `subject_arg` names.
    Moves {
        rule: &'static Rule,
        subject_arg: &'static str,
    },
}

impl Role {
    /// The transition the command takes, if it takes one.
    pub fn rule(self) -> Option<&'static Rule> {
        match self {
            Role::Plain | Role::Reads => None,
            Role::Creates(rule) | Role::Moves { rule, .. } => Some(rule),
        }
    }

    /// The id of the argument that names the subject the command moves, if any.
    pub fn subject_arg(self) -> Option<&'static str> {
        match self {
            Role::Plain | Role::Reads | Role::Creates(_) => None,
            Role::Moves { subject_arg, .. } => Some(subject_arg),
        }
    }
}

/// A command as clap is told to declare it: no program name in the arguments,
/// its help as the text `--help` shows, and each value named by its argument's id.
pub fn declare(
    name: &'static str,
    help: &'static str,
    args: impl FnOnce(ClapCommand) -> ClapCommand,
) -> ClapCommand {
    let mut command = ClapCommand::new(name).no_binary_name(true);
    if !help.is_empty() {
        command = command.about(help);
    }
    args(command).mut_args(|arg| {
        let id = arg.get_id().to_string();
        arg.value_name(id)
    })
}

/// An unusable run because the arguments of `name` are wrong, for `why`.
pub fn argument_problem(name: &str, why: impl Into<String>) -> ErrorInfo {
    ErrorInfo::new(
        format!("the arguments of '{name}' are wrong"),
        why,
        format!("run '{name} --help' to see the arguments"),
    )
}

/// Where the app was started. `program` is the words that start it (a binary's
/// path, or an interpreter, its flags and a script), the last of which is the
/// entry. `root` is the directory the ledger is kept under, so a command run
/// from there reaches the same ledger.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Launch {
    Launched {
        program: Vec<String>,
        root: PathBuf,
    },
    /// Not known: where to run a line would be a guess, so none is given.
    NoLaunch,
}

impl Launch {
    /// The last word of the program: what was started.
    pub fn entry(&self) -> Option<&str> {
        match self {
            Launch::Launched { program, .. } => program.last().map(String::as_str),
            Launch::NoLaunch => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Word {
    Literal(String),
    Slot(String),
    SubjectWord(String),
}

/// An argument of a command as the command declared it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ArgumentSpec {
    pub dest: String,
    /// `--name`; `None` for a positional argument.
    pub flag: Option<String>,
    pub required: bool,
    pub help: String,
    pub takes_value: bool,
    pub choices: Option<Vec<String>>,
}

/// A command as the contract sees it: its name, its help, its arguments and
/// what it does to the machine.
#[derive(Clone, Debug)]
pub struct CommandSpec {
    pub name: String,
    pub help: String,
    pub arguments: Vec<ArgumentSpec>,
    pub role: Role,
}

impl CommandSpec {
    /// The command as clap was told to declare it. `built` has no program name
    /// in its arguments, and no help argument of clap's own yet.
    pub fn of(name: &str, help: &str, built: &ClapCommand, role: Role) -> CommandSpec {
        let arguments = built
            .get_arguments()
            .map(|arg| {
                let choices: Vec<String> = arg
                    .get_possible_values()
                    .iter()
                    .map(|value| value.get_name().to_string())
                    .collect();
                ArgumentSpec {
                    dest: arg.get_id().as_str().to_string(),
                    flag: arg.get_long().map(|long| format!("--{long}")),
                    required: arg.is_required_set(),
                    help: arg
                        .get_help()
                        .map(|help| help.to_string())
                        .unwrap_or_default(),
                    takes_value: arg.get_action().takes_values(),
                    choices: if choices.is_empty() {
                        None
                    } else {
                        Some(choices)
                    },
                }
            })
            .collect();
        CommandSpec {
            name: name.to_string(),
            help: help.to_string(),
            arguments,
            role,
        }
    }

    /// The name of the transition the command takes, if it takes one.
    pub fn transition(&self) -> Option<&'static str> {
        self.role.rule().map(|rule| rule.name())
    }

    /// The id of the argument that holds the subject's id, if there is one.
    pub fn subject_dest(&self) -> Option<&'static str> {
        self.role.subject_arg()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Param {
    Positional {
        name: String,
        required: bool,
        help: String,
        choices: Option<Vec<String>>,
    },
    Flagged {
        name: String,
        flag: String,
        required: bool,
        takes_value: bool,
        help: String,
        choices: Option<Vec<String>>,
    },
}

impl Param {
    pub fn name(&self) -> &str {
        match self {
            Param::Positional { name, .. } | Param::Flagged { name, .. } => name,
        }
    }

    pub fn required(&self) -> bool {
        match self {
            Param::Positional { required, .. } | Param::Flagged { required, .. } => *required,
        }
    }
}

fn param_of(arg: &ArgumentSpec) -> Param {
    match &arg.flag {
        None => Param::Positional {
            name: arg.dest.clone(),
            required: arg.required,
            help: arg.help.clone(),
            choices: arg.choices.clone(),
        },
        Some(flag) => Param::Flagged {
            name: arg.dest.clone(),
            flag: flag.clone(),
            required: arg.required,
            takes_value: arg.takes_value,
            help: arg.help.clone(),
            choices: arg.choices.clone(),
        },
    }
}

/// The command that takes a transition, as the words to run and the params it
/// accepts. `words` follow `name` and hold only what must be given: the
/// required arguments. `params` describe every argument, required or not.
/// `subject` is the subject id the line is for, and the one `SubjectWord` in
/// `words` holds it; with no subject there is none.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CommandLine {
    pub name: String,
    pub subject: Option<String>,
    pub words: Vec<Word>,
    pub params: Vec<Param>,
}

impl CommandLine {
    /// The short form people read: the name and, when there is one, the subject.
    pub fn command(&self) -> String {
        match &self.subject {
            None => self.name.clone(),
            Some(subject) => format!("{} {subject}", self.name),
        }
    }

    /// The name and then the words: what a step lists as its `argv`.
    pub fn argv(&self) -> Vec<Word> {
        let mut argv = vec![Word::Literal(self.name.clone())];
        argv.extend(self.words.iter().cloned());
        argv
    }
}

/// The commands tied to `transition`, in the order of their names. The first is
/// the one a next step names, and a guide lists them all.
pub fn commands_for<'a>(transition: &str, specs: &'a [CommandSpec]) -> Vec<&'a CommandSpec> {
    let mut found: Vec<&CommandSpec> = specs
        .iter()
        .filter(|spec| spec.transition() == Some(transition))
        .collect();
    found.sort_by(|a, b| a.name.cmp(&b.name));
    found
}

/// What takes a transition: a command, or nothing. Either way there is a line
/// to show; only `hand_off_line` needs to know which.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum TransitionLine {
    /// The command that takes the transition, as the words to run.
    Command(CommandLine),
    /// No command takes the transition: it is named as it is, with no words.
    NoCommand(CommandLine),
}

impl TransitionLine {
    pub fn line(&self) -> &CommandLine {
        match self {
            TransitionLine::Command(line) | TransitionLine::NoCommand(line) => line,
        }
    }

    pub fn into_line(self) -> CommandLine {
        match self {
            TransitionLine::Command(line) | TransitionLine::NoCommand(line) => line,
        }
    }
}

/// The command line that takes `transition` for `subject`.
///
/// The command is the first one tied to the transition, by name. Its words are
/// the positional arguments in the order they were declared, then the required
/// options. A transition no command takes is named as it is, with no words.
pub fn command_line(
    transition: &str,
    subject: Option<&str>,
    specs: &[CommandSpec],
) -> TransitionLine {
    match commands_for(transition, specs).first() {
        None => TransitionLine::NoCommand(CommandLine {
            name: transition.to_string(),
            subject: None,
            words: Vec::new(),
            params: Vec::new(),
        }),
        Some(spec) => TransitionLine::Command(line_of(spec, subject)),
    }
}

/// The command line of one command: used for the command a transition names,
/// and for a command that takes no transition.
fn line_of(spec: &CommandSpec, subject: Option<&str>) -> CommandLine {
    // A command with no subject argument has nowhere to put a subject id.
    let dest = spec.subject_dest();
    let subject = if dest.is_some() { subject } else { None };
    let value = |arg: &ArgumentSpec| match subject {
        Some(subject) if dest == Some(arg.dest.as_str()) => Word::SubjectWord(subject.to_string()),
        _ => Word::Slot(arg.dest.clone()),
    };
    let given: Vec<&ArgumentSpec> = spec
        .arguments
        .iter()
        .filter(|arg| arg.required || (dest == Some(arg.dest.as_str()) && subject.is_some()))
        .collect();
    let mut words: Vec<Word> = given
        .iter()
        .filter(|arg| arg.flag.is_none())
        .map(|arg| value(arg))
        .collect();
    for arg in &given {
        if let Some(flag) = &arg.flag {
            words.push(Word::Literal(flag.clone()));
            if arg.takes_value {
                words.push(value(arg));
            }
        }
    }
    CommandLine {
        name: spec.name.clone(),
        subject: subject.map(str::to_string),
        words,
        params: spec.arguments.iter().map(param_of).collect(),
    }
}

/// A slot as it is typed: `"<param>"`, for the reader to replace inside the
/// quotes. The quotes stay when the reader puts a value with spaces in place of
/// `<param>`, so the value stays one argument. They are double quotes, so `$`,
/// a backtick, a backslash and `"` in the value still need a backslash before
/// each. This is the one place a slot becomes text.
pub fn slot_text(param: &str) -> String {
    format!("\"<{param}>\"")
}

/// Text as a shell reads it as one word: left alone when it holds only
/// characters a shell never treats specially, otherwise in single quotes.
fn shell_quote(text: &str) -> String {
    if text.is_empty() {
        return "''".to_string();
    }
    let safe = |c: char| c.is_ascii_alphanumeric() || "_@%+=:,./-".contains(c);
    if text.chars().all(safe) {
        return text.to_string();
    }
    format!("'{}'", text.replace('\'', "'\"'\"'"))
}

/// One word as it is typed: a slot by `slot_text`, anything else quoted for the shell.
pub fn word_text(word: &Word) -> String {
    match word {
        Word::Slot(param) => slot_text(param),
        Word::Literal(text) | Word::SubjectWord(text) => shell_quote(text),
    }
}

/// One line a person can run: from the project root, as themselves, the command.
///
/// The person's name is a slot because the caller does not choose who the
/// human is; it is their decision, and only they may put it there.
fn hand_off(line: &CommandLine, program: &[String], root: &Path) -> String {
    let actor = format!(
        "{}{}",
        shell_quote(&format!("{ACTOR_VAR}={}:", ActorKind::Human.as_str())),
        slot_text(HUMAN_NAME)
    );
    launch_line(line, program, root, &actor)
}

/// `cd <root> && <actor> <program> <words>`: `actor` is the already typed
/// `AGENTAPP_ACTOR=...` part.
fn launch_line(line: &CommandLine, program: &[String], root: &Path, actor: &str) -> String {
    let mut run: Vec<Word> = program
        .iter()
        .map(|word| Word::Literal(word.clone()))
        .collect();
    run.extend(line.argv());
    let run: Vec<String> = run.iter().map(word_text).collect();
    format!(
        "cd {} && {actor} {}",
        shell_quote(&root.display().to_string()),
        run.join(" ")
    )
}

/// Whether a line can be handed to a person, and the line if so.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum HandOff {
    PersonLine(String),
    /// Where the app was started is not known.
    NoLaunch,
    /// No command takes the transition.
    NoCommand,
}

/// Whether a line can be handed to a person for a transition, and the line if
/// so.
///
/// This is the one place that decides it: the step in an envelope and the
/// contract of an app read the same answer. `route` is what `command_line`
/// found for the transition. Whether the transition is a person's at all is
/// not decided here (see `human_only`).
pub fn hand_off_line(route: &TransitionLine, launch: &Launch) -> HandOff {
    let TransitionLine::Command(line) = route else {
        return HandOff::NoCommand;
    };
    match launch {
        Launch::Launched { program, root } => HandOff::PersonLine(hand_off(line, program, root)),
        Launch::NoLaunch => HandOff::NoLaunch,
    }
}

/// Whether a line can be handed to another actor than a person, and the line if
/// so: `AGENTAPP_ACTOR=<the named actor>` for a named approver, and for "an
/// actor other than X" a slot in the place of the actor, as the human's name is.
pub fn actor_hand_off_line(route: &TransitionLine, launch: &Launch, who: &Handover) -> HandOff {
    let TransitionLine::Command(line) = route else {
        return HandOff::NoCommand;
    };
    let Launch::Launched { program, root } = launch else {
        return HandOff::NoLaunch;
    };
    let actor = match who {
        Handover::Named(named) => shell_quote(&format!("{ACTOR_VAR}={named}")),
        Handover::OtherThan(other) => format!(
            "{}{}",
            shell_quote(&format!("{ACTOR_VAR}=")),
            slot_text(&format!("actor other than {other}"))
        ),
    };
    HandOff::PersonLine(launch_line(line, program, root, &actor))
}

/// Who may take a transition, and whether a person can be handed a line for it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Who {
    /// Only a person may take it.
    HumanOnly { hand_off: HandOff },
    /// Not human only: these kinds of actor may take it, by name.
    Open { actors: Vec<ActorKind> },
}

fn who_of(actors: &[ActorKind], route: &TransitionLine, launch: &Launch) -> Who {
    if !human_only(actors) {
        let mut kinds = actors.to_vec();
        kinds.sort();
        kinds.dedup();
        return Who::Open { actors: kinds };
    }
    Who::HumanOnly {
        hand_off: hand_off_line(route, launch),
    }
}

/// A transition: its states, the command that takes it (`line`), all the
/// commands tied to it (`taken_by`, in the order of their names) and who may.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TransitionEntry {
    pub name: String,
    /// Empty: the transition creates a subject.
    pub from_states: Vec<String>,
    pub to_state: String,
    pub line: CommandLine,
    pub taken_by: Vec<String>,
    pub who: Who,
}

/// A command that takes no transition. `reads` says it only reads; the word is
/// a promise by the command's author, and nothing checks it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OtherCommand {
    pub name: String,
    pub help: String,
    pub line: CommandLine,
    pub reads: bool,
}

/// How a caller names itself: the variable, and the two forms of its value.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ActorRule {
    pub env_var: &'static str,
    pub ai_form: String,
    pub human_form: String,
}

/// What an app offers. `others` are the app's commands with no transition, by
/// name; `builtin_reads` are the built-in commands that only read, by name.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AppContract {
    pub package: String,
    pub summary: String,
    pub states: Vec<String>,
    pub transitions: Vec<TransitionEntry>,
    pub others: Vec<OtherCommand>,
    pub builtin_reads: Vec<OtherCommand>,
    pub actor: ActorRule,
    pub launch: Launch,
}

/// The commands that take no transition, by name: the one place that says
/// which of them only read, from the role each was declared with.
fn commands_of(specs: &[CommandSpec]) -> Vec<OtherCommand> {
    let mut sorted: Vec<&CommandSpec> = specs.iter().collect();
    sorted.sort_by(|a, b| a.name.cmp(&b.name));
    sorted
        .into_iter()
        .filter_map(|spec| {
            let reads = match spec.role {
                Role::Reads => true,
                Role::Plain => false,
                // A transition's command is listed with its transition.
                Role::Creates(_) | Role::Moves { .. } => return None,
            };
            Some(OtherCommand {
                name: spec.name.clone(),
                help: spec.help.clone(),
                line: line_of(spec, None),
                reads,
            })
        })
        .collect()
}

/// What the app offers, in work order. The only builder of an `AppContract`.
///
/// `specs` are the app's commands and `builtin_specs` the built-in ones.
pub fn app_contract(
    package: &str,
    summary: &str,
    machine: &Machine,
    specs: &[CommandSpec],
    builtin_specs: &[CommandSpec],
    launch: &Launch,
) -> AppContract {
    let (states, ordered) = work_order(machine);
    let transitions = ordered
        .into_iter()
        .map(|rule| {
            let route = command_line(rule.name(), None, specs);
            TransitionEntry {
                name: rule.name().to_string(),
                from_states: rule
                    .from_states()
                    .iter()
                    .map(|state| state.to_string())
                    .collect(),
                to_state: rule.to_state().to_string(),
                taken_by: commands_for(rule.name(), specs)
                    .iter()
                    .map(|spec| spec.name.clone())
                    .collect(),
                who: who_of(rule.actors(), &route, launch),
                line: route.into_line(),
            }
        })
        .collect();
    AppContract {
        package: package.to_string(),
        summary: summary.to_string(),
        states: states.into_iter().map(str::to_string).collect(),
        transitions,
        others: commands_of(specs),
        builtin_reads: commands_of(builtin_specs)
            .into_iter()
            .filter(|command| command.reads)
            .collect(),
        actor: ActorRule {
            env_var: ACTOR_VAR,
            ai_form: format!("{}:<agent name>", ActorKind::Ai.as_str()),
            human_form: format!("{}:<{HUMAN_NAME}>", ActorKind::Human.as_str()),
        },
        launch: launch.clone(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::apps::{plan, viewpoint};

    fn sample_launch() -> Launch {
        Launch::Launched {
            program: vec![
                "python3".to_string(),
                "-I".to_string(),
                "/sample/manage.py".to_string(),
            ],
            root: PathBuf::from("/sample"),
        }
    }

    fn plan_specs() -> Vec<CommandSpec> {
        plan::app().unwrap().specs()
    }

    fn slot(name: &str) -> Word {
        Word::Slot(name.to_string())
    }

    fn literal(text: &str) -> Word {
        Word::Literal(text.to_string())
    }

    #[test]
    fn a_line_for_a_known_subject_puts_the_subject_in_and_asks_for_the_rest() {
        let route = command_line("approve", Some("P-1"), &plan_specs());
        assert!(matches!(route, TransitionLine::Command(_)));
        let line = route.into_line();
        assert_eq!(line.name, "approve");
        assert_eq!(line.command(), "approve P-1");
        assert_eq!(
            line.words,
            [
                Word::SubjectWord("P-1".to_string()),
                literal("--reason"),
                slot("reason")
            ]
        );
        assert_eq!(line.params.len(), 2);
        assert!(line.params.iter().all(Param::required));
    }

    #[test]
    fn a_line_with_no_subject_leaves_the_subject_a_slot() {
        let line = command_line("approve", None, &plan_specs()).into_line();
        assert_eq!(line.command(), "approve");
        assert_eq!(
            line.words,
            [slot("plan_id"), literal("--reason"), slot("reason")]
        );
        let new = command_line("new", None, &plan_specs()).into_line();
        assert_eq!(new.words, [slot("title")]);
        // A creating command has no subject argument, so a subject given is not used.
        let new = command_line("new", Some("P-5"), &plan_specs()).into_line();
        assert_eq!(new.subject, None);
        assert_eq!(new.words, [slot("title")]);
    }

    #[test]
    fn an_optional_argument_is_a_param_but_not_a_word() {
        let specs = plan_specs();
        let hello = specs.iter().find(|spec| spec.name == "hello").unwrap();
        let line = line_of(hello, None);
        assert!(line.words.is_empty());
        assert_eq!(line.params.len(), 1);
        assert!(!line.params[0].required());
        assert_eq!(line.params[0].name(), "who");
    }

    #[test]
    fn a_transition_no_command_takes_is_named_as_it_is() {
        let route = command_line("approve", Some("P-1"), &[]);
        assert!(matches!(route, TransitionLine::NoCommand(_)));
        let line = route.into_line();
        assert_eq!(line.command(), "approve");
        assert!(line.words.is_empty());
        assert!(line.params.is_empty());
    }

    #[test]
    fn a_choice_is_kept_on_the_param() {
        let specs = viewpoint::app().unwrap().specs();
        let list = specs.iter().find(|spec| spec.name == "list").unwrap();
        let line = line_of(list, None);
        match &line.params[0] {
            Param::Flagged { choices, help, .. } => {
                assert_eq!(help, "Only viewpoints in this state.");
                assert_eq!(choices.as_ref().unwrap().len(), 5);
            }
            other => panic!("expected an option, got {other:?}"),
        }
    }

    #[test]
    fn a_human_step_is_handed_over_as_a_line_from_the_project_root() {
        let specs = plan_specs();
        let route = command_line("approve", Some("P-1"), &specs);
        assert_eq!(
            hand_off_line(&route, &sample_launch()),
            HandOff::PersonLine(
                "cd /sample && AGENTAPP_ACTOR=human:\"<name>\" python3 -I /sample/manage.py \
                 approve P-1 --reason \"<reason>\""
                    .to_string()
            )
        );
    }

    #[test]
    fn no_line_is_given_when_the_launch_or_the_command_is_unknown() {
        let specs = plan_specs();
        let route = command_line("approve", Some("P-1"), &specs);
        assert_eq!(hand_off_line(&route, &Launch::NoLaunch), HandOff::NoLaunch);
        let without: Vec<CommandSpec> = specs
            .into_iter()
            .filter(|spec| spec.name != "approve")
            .collect();
        let route = command_line("approve", Some("P-1"), &without);
        assert_eq!(hand_off_line(&route, &sample_launch()), HandOff::NoCommand);
        // Not knowing the command is the answer even when the launch is not known either.
        assert_eq!(hand_off_line(&route, &Launch::NoLaunch), HandOff::NoCommand);
    }

    #[test]
    fn a_path_with_a_space_or_a_quote_stays_one_word() {
        let specs = plan_specs();
        let route = command_line("approve", Some("P-1"), &specs);
        let launch = Launch::Launched {
            program: vec!["/my dir/plan".to_string()],
            root: PathBuf::from("/it's here"),
        };
        match hand_off_line(&route, &launch) {
            HandOff::PersonLine(text) => {
                assert!(text.starts_with("cd '/it'\"'\"'s here' && "), "{text}");
                assert!(text.contains(" '/my dir/plan' approve P-1 "), "{text}");
            }
            other => panic!("expected a line, got {other:?}"),
        }
        assert_eq!(shell_quote(""), "''");
    }

    #[test]
    fn the_contract_lists_the_transitions_in_work_order_with_who_may() {
        let app = viewpoint::app().unwrap();
        let contract = app_contract(
            app.package(),
            app.summary(),
            app.machine(),
            &app.specs(),
            &[],
            &Launch::NoLaunch,
        );
        let names: Vec<&str> = contract
            .transitions
            .iter()
            .map(|t| t.name.as_str())
            .collect();
        assert_eq!(
            names,
            ["propose", "adopt", "reject", "revise", "retire", "decline"]
        );
        assert_eq!(
            contract.states,
            ["proposed", "active", "rejected", "revising", "retired"]
        );
        assert!(matches!(contract.transitions[0].who, Who::Open { .. }));
        assert_eq!(
            contract.transitions[1].who,
            Who::HumanOnly {
                hand_off: HandOff::NoLaunch
            }
        );
        let others: Vec<&str> = contract.others.iter().map(|c| c.name.as_str()).collect();
        assert_eq!(others, ["checklist", "list", "search", "show", "stats"]);
        assert_eq!(contract.transitions[1].taken_by, ["adopt"]);
    }
}
