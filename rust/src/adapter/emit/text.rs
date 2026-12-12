//! The skill and the AGENTS.md section: one body, written from the contract.

use serde_json::Value;

use crate::adapter::contract::{
    AppContract, CommandLine, HandOff, Launch, Param, TransitionEntry, Who, Word, slot_text,
    word_text,
};

use super::python::json_dumps;
use super::{Rendered, SKILL_DESCRIPTION_MAX, SKILL_NAME_MAX, Settings, TAKE_CONTENT};

/// What a run prints, named field by field. The envelope has no notes of its
/// own to build this from, so the sentence is held here, and the goldens pin it.
const OUTPUT: &str = "Each run prints one JSON object: `status` (one of `ok`, `refused`, \
     `failed`, `unusable`), `command` (the command that ran), `actor`, `text`, `data`, \
     `state`, `next` (the steps that can follow, with `allowed` and `needs` when a person is \
     needed), `error` (what went wrong, with `fix` and `dont`) and `record`. Read `status` and \
     `next` before you decide what to do.";

/// The command and the words that must be given, typed as the hand-off line types them.
fn line_text(line: &CommandLine) -> String {
    let mut parts = vec![line.name.clone()];
    parts.extend(line.words.iter().map(word_text));
    parts.join(" ")
}

/// `line_text` and then the arguments that may be left out, in brackets.
fn usage(line: &CommandLine) -> String {
    let given: Vec<&str> = line
        .words
        .iter()
        .filter_map(|word| match word {
            Word::Literal(text) => Some(text.as_str()),
            Word::Slot(_) | Word::SubjectWord(_) => None,
        })
        .collect();
    let mut parts = vec![line_text(line)];
    for param in &line.params {
        if param.required() {
            continue;
        }
        match param {
            Param::Positional { name, .. } => parts.push(format!("[{}]", slot_text(name))),
            Param::Flagged {
                name,
                flag,
                takes_value,
                ..
            } if !given.contains(&flag.as_str()) => parts.push(if *takes_value {
                format!("[{flag} {}]", slot_text(name))
            } else {
                format!("[{flag}]")
            }),
            Param::Flagged { .. } => {}
        }
    }
    parts.join(" ")
}

fn who_text(who: &Who) -> String {
    match who {
        Who::HumanOnly { .. } => "human only".to_string(),
        Who::Open { actors } => {
            let mut kinds: Vec<&str> = actors.iter().map(|kind| kind.as_str()).collect();
            kinds.sort_unstable();
            kinds.join(" or ")
        }
    }
}

fn cell(text: &str) -> String {
    text.replace('|', "\\|")
}

fn hand_off_text(handed: &HandOff, entry: &TransitionEntry) -> String {
    match handed {
        HandOff::PersonLine(text) => format!("`{text}`"),
        HandOff::NoLaunch => format!(
            "no line is available (the app was not started from its entry script); \
             tell the person which command takes it: `{}`",
            line_text(&entry.line)
        ),
        HandOff::NoCommand => "no command takes it yet; tell the person so".to_string(),
    }
}

fn body(contract: &AppContract) -> String {
    let actor = &contract.actor;
    let ai = format!("{}={}", actor.env_var, actor.ai_form);
    let mut lines = vec![
        contract.summary.clone(),
        String::new(),
        "### Who you are".to_string(),
        String::new(),
    ];
    lines.push(format!(
        "Set `{ai}` on every call to the app, written literally with your own agent name. \
         Do not build the value with `$` or a command substitution: the hook that \
         `emit hook` writes, where it is installed, blocks such a value. \
         Never claim `{}`: only a person says that, and a step that needs \
         one is theirs.",
        actor.human_form
    ));
    match &contract.launch {
        Launch::Launched { program, root } => {
            let start: Vec<String> = program
                .iter()
                .map(|word| word_text(&Word::Literal(word.clone())))
                .collect();
            lines.push(format!(
                "Run the app from `{}`: `{ai} {} <command>`.",
                root.display(),
                start.join(" ")
            ));
        }
        Launch::NoLaunch => {}
    }
    lines.extend(
        [
            "",
            "### Transitions",
            "",
            "| transition | from | to | who | command |",
            "|---|---|---|---|---|",
        ]
        .map(str::to_string),
    );
    for transition in &contract.transitions {
        let source = if transition.from_states.is_empty() {
            "(new)".to_string()
        } else {
            transition.from_states.join(", ")
        };
        let command = if transition.taken_by.is_empty() {
            "(no command yet)".to_string()
        } else {
            cell(&line_text(&transition.line))
        };
        lines.push(format!(
            "| {} | {} | {} | {} | `{command}` |",
            transition.name,
            cell(&source),
            transition.to_state,
            who_text(&transition.who)
        ));
    }
    lines.extend(["", "### Steps only a person may take", ""].map(str::to_string));
    let human: Vec<(&TransitionEntry, &HandOff)> = contract
        .transitions
        .iter()
        .filter_map(|transition| match &transition.who {
            Who::HumanOnly { hand_off } => Some((transition, hand_off)),
            Who::Open { .. } => None,
        })
        .collect();
    if human.is_empty() {
        lines.push("There are none: every transition is open to you.".to_string());
    } else {
        lines.push(
            "Do not run these. Hand the person the line as it is, and wait for them; \
             they replace `<name>` and the other places in angle brackets, keeping the \
             quotes around each, so a value with spaces stays one argument. Tell them that \
             inside those double quotes `$`, a backtick, `\\` and `\"` still mean something \
             to the shell, so each needs a `\\` before it in a value."
                .to_string(),
        );
        lines.push(String::new());
        for (transition, handed) in human {
            lines.push(format!(
                "- `{}`: {}",
                transition.name,
                hand_off_text(handed, transition)
            ));
        }
    }
    lines.extend(["", "### Other commands", ""].map(str::to_string));
    if contract.others.is_empty() {
        lines.push("The app has no commands besides its transitions.".to_string());
    } else {
        for other in &contract.others {
            lines.push(format!("- `{}`: {}", usage(&other.line), other.help));
        }
    }
    lines.push(
        "`status` shows each subject's state and what is allowed now, `guide` shows the \
         transitions above, and `audit why <subject>` shows who took each step."
            .to_string(),
    );
    lines.extend(["", "### Reading", ""].map(str::to_string));
    lines.push(
        "Do not read the ledger file yourself. Use the read commands above, and the `next` \
         steps of each run to see what may come after."
            .to_string(),
    );
    lines.extend(["", "### Output", ""].map(str::to_string));
    lines.push(OUTPUT.to_string());
    lines.join("\n") + "\n"
}

/// The name of a skill from the package's: lower case, and a `-` for anything
/// but a letter, a digit or a `-`, cut to the longest name.
fn skill_name(package: &str) -> String {
    package
        .to_lowercase()
        .chars()
        .map(|c| {
            if matches!(c, 'a'..='z' | '0'..='9' | '-') {
                c
            } else {
                '-'
            }
        })
        .take(SKILL_NAME_MAX)
        .collect()
}

pub fn render_skill(contract: &AppContract) -> Rendered {
    let name = skill_name(&contract.package);
    let description = format!(
        "Use when working with the {} app: {}",
        contract.package, contract.summary
    );
    let description: String = description.chars().take(SKILL_DESCRIPTION_MAX).collect();
    // The value is quoted as JSON (a YAML double-quoted string): a plain one cannot hold ": ".
    let head = format!(
        "---\nname: {name}\ndescription: {}\n---\n\n",
        json_dumps(&Value::String(description))
    );
    let notes = format!(
        "Save this as SKILL.md in a skill directory named {name}, for example \
         .claude/skills/{name}/SKILL.md in the project (or under $HOME/.claude/skills for \
         every project). {TAKE_CONTENT}"
    );
    Rendered {
        filename: "SKILL.md".to_string(),
        content: head + &body(contract),
        notes,
        settings: Settings::NoSettings,
    }
}

pub fn render_agents(contract: &AppContract) -> Rendered {
    let content = format!("## {}\n\n{}", contract.package, body(contract));
    let notes = format!(
        "Paste this section into the AGENTS.md of the project that uses the {0} \
         app; it starts with its own `## {0}` heading. {TAKE_CONTENT}",
        contract.package
    );
    Rendered {
        filename: "AGENTS-section.md".to_string(),
        content,
        notes,
        settings: Settings::NoSettings,
    }
}
