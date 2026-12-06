"""emit: what an app offers, written for the agent that will use it (skill, AGENTS.md, hook).

Everything here is pure: it reads an ``AppContract`` and returns text. It does
not touch the file system, the environment or the clock, and it writes nothing;
the ``emit`` built-in only prints what this module renders.

Three targets, one source:

- ``render_skill``: a Claude Code skill (``SKILL.md``).
- ``render_agents``: a section to paste into ``AGENTS.md``.
- ``render_hook``: a Claude Code ``PreToolUse`` hook, a standalone Python script.

The skill and the section share one body (``_body``). The hook is not a
description but a check: its rules come from ``hook_rules`` (which commands
only a person may run, where the entry script is), and the script decides on
its own, with the standard library only, when Claude Code runs it.
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from typing import Callable, assert_never

from agentapp.domain.actor import ActorKind, actor_text
from agentapp.domain.plain import plain
from agentapp.management.contract import (
    HAND_OFF_PREFIX,
    AppContract,
    CommandLine,
    HandOff,
    HumanOnly,
    Launch,
    Launched,
    Literal,
    NoLaunch,
    OptionParam,
    PersonLine,
    Positional,
    TransitionEntry,
    Who,
    slot_text,
    word_text,
)
from agentapp.management.envelope import FieldNote, envelope_fields

SKILL_NAME_MAX = 64
SKILL_DESCRIPTION_MAX = 1024
HOOK_FILENAME = "agentapp_hook.py"

TAKE_CONTENT = (
    "emit prints one JSON envelope and writes no file; take the content of the file "
    "from it with `jq -r .data.content`."
)


@dataclass(frozen=True)
class Rendered:
    """One thing emitted: the name to save it under, its text, and where it goes."""

    filename: str
    content: str
    notes: str


# The body shared by the skill and the AGENTS.md section.

def _line_text(line: CommandLine) -> str:
    """The command and the words that must be given, typed as the hand-off line types them."""
    return " ".join([line.name, *(word_text(w) for w in line.words)])


def _usage(line: CommandLine) -> str:
    """``_line_text`` and then the arguments that may be left out, in brackets."""
    given = {w.text for w in line.words if isinstance(w, Literal)}
    optional = []
    for param in line.params:
        if param.required:
            continue
        if isinstance(param, Positional):
            optional.append(f"[{slot_text(param.name)}]")
        elif isinstance(param, OptionParam) and param.flag not in given:
            optional.append(
                f"[{param.flag} {slot_text(param.name)}]" if param.takes_value else f"[{param.flag}]"
            )
    return " ".join([_line_text(line), *optional])


def _who_text(who: Who) -> str:
    if isinstance(who, HumanOnly):
        return "human only"
    return " or ".join(sorted(kind.value for kind in who.actors))


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _hand_off_text(handed: HandOff, entry: TransitionEntry) -> str:
    if isinstance(handed, PersonLine):
        return f"`{handed.text}`"
    if isinstance(handed, NoLaunch):
        return (
            "no line is available (the app was not started from its entry script); "
            f"tell the person which command takes it: `{_line_text(entry.line)}`"
        )
    return "no command takes it yet; tell the person so"


def _body(contract: AppContract) -> str:
    actor = contract.actor
    ai = f"{actor.env_var}={actor.ai_form}"
    lines = [contract.summary, "", "### Who you are", ""]
    lines.append(
        f"Set `{ai}` on every call to the app, written literally with your own agent name. "
        "Do not build the value with `$` or a command substitution: the hook that "
        "`emit hook` writes, where it is installed, blocks such a value. "
        f"Never claim `{actor.human_form}`: only a person says that, and a step that needs "
        "one is theirs."
    )
    match contract.launch:
        case Launch(entry=entry, root=root):
            start = " ".join(shlex.quote(p) for p in (*HAND_OFF_PREFIX, str(entry)))
            lines.append(f"Run the app from `{root}`: `{ai} {start} <command>`.")
        case NoLaunch():
            pass
        case unknown:
            assert_never(unknown)
    lines += ["", "### Transitions", ""]
    lines += ["| transition | from | to | who | command |", "|---|---|---|---|---|"]
    for t in contract.transitions:
        source = ", ".join(t.from_states) or "(new)"
        command = _cell(_line_text(t.line)) if t.taken_by else "(no command yet)"
        lines.append(
            f"| {t.name} | {_cell(source)} | {t.to_state} | {_who_text(t.who)} | `{command}` |"
        )
    lines += ["", "### Steps only a person may take", ""]
    human = [t for t in contract.transitions if isinstance(t.who, HumanOnly)]
    if human:
        lines.append(
            "Do not run these. Hand the person the line as it is, and wait for them; "
            "they replace `<name>` and the other places in angle brackets, keeping the "
            "quotes around each, so a value with spaces stays one argument. Tell them that "
            "inside those double quotes `$`, a backtick, `\\` and `\"` still mean something "
            "to the shell, so each needs a `\\` before it in a value."
        )
        lines.append("")
        for t in human:
            assert isinstance(t.who, HumanOnly)
            lines.append(f"- `{t.name}`: {_hand_off_text(t.who.hand_off, t)}")
    else:
        lines.append("There are none: every transition is open to you.")
    lines += ["", "### Other commands", ""]
    if contract.others:
        for o in contract.others:
            lines.append(f"- `{_usage(o.line)}`: {o.help}")
    else:
        lines.append("The app has no commands besides its transitions.")
    lines.append(
        "`status` shows each subject's state and what is allowed now, `guide` shows the "
        "transitions above, and `audit why <subject>` shows who took each step."
    )
    lines += ["", "### Reading", ""]
    lines.append(
        "Do not read the ledger file yourself. Use the read commands above, and the `next` "
        "steps of each run to see what may come after."
    )
    lines += ["", "### Output", ""]
    lines.append(_output_paragraph(envelope_fields()))
    return "\n".join(lines) + "\n"


def _listed(items: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``; empty for no items."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _part_text(note: FieldNote) -> str:
    """A field inside another: its name, then what it holds as a phrase after it."""
    return f"`{note.name}` {note.describe}" if note.describe else f"`{note.name}`"


def _field_text(note: FieldNote) -> str:
    """A field of the envelope: its name, and in brackets what it holds and its parts."""
    inside = [note.describe] if note.describe else []
    if note.parts:
        inside.append("with " + _listed([_part_text(p) for p in note.parts]))
    return f"`{note.name}` ({', '.join(inside)})" if inside else f"`{note.name}`"


def _output_paragraph(notes: tuple[FieldNote, ...]) -> str:
    """What a run prints, named field by field from the envelope's own description."""
    first = _listed([f"`{n.name}`" for n in notes if n.read_first])
    text = f"Each run prints one JSON object: {_listed([_field_text(n) for n in notes])}."
    return f"{text} Read {first} before you decide what to do." if first else text


def _skill_name(package: str) -> str:
    return re.sub(r"[^a-z0-9-]", "-", package.lower())[:SKILL_NAME_MAX]


def render_skill(contract: AppContract) -> Rendered:
    name = _skill_name(contract.package)
    description = f"Use when working with the {contract.package} app: {contract.summary}"
    # The value is quoted as JSON (a YAML double-quoted string): a plain one cannot hold ": ".
    head = f"---\nname: {name}\ndescription: {json.dumps(description[:SKILL_DESCRIPTION_MAX])}\n---\n\n"
    notes = (
        f"Save this as SKILL.md in a skill directory named {name}, for example "
        f".claude/skills/{name}/SKILL.md in the project (or under $HOME/.claude/skills for "
        f"every project). {TAKE_CONTENT}"
    )
    return Rendered("SKILL.md", head + _body(contract), notes)


def render_agents(contract: AppContract) -> Rendered:
    content = f"## {contract.package}\n\n{_body(contract)}"
    notes = (
        f"Paste this section into the AGENTS.md of the project that uses the {contract.package} "
        f"app; it starts with its own `## {contract.package}` heading. {TAKE_CONTENT}"
    )
    return Rendered("AGENTS-section.md", content, notes)


# The hook: its rules, and the script that applies them.

@dataclass(frozen=True)
class HookCommand:
    """A command only a person may run, and what to tell the caller instead."""

    command: str
    hand_off: HandOff


@dataclass(frozen=True)
class HookRules:
    """``entry`` is where the app was started: the hook looks for the entry
    script's file name in a command, and has none to look for with ``NoLaunch``."""

    env_var: str
    entry: Launched
    commands: tuple[HookCommand, ...]


def hook_rules(contract: AppContract) -> HookRules:
    """The rules of the hook: every command of every human-only transition, all
    sharing that transition's hand-off, and where the app was started."""
    commands = tuple(
        HookCommand(name, t.who.hand_off)
        for t in contract.transitions
        if isinstance(t.who, HumanOnly)
        for name in t.taken_by
    )
    return HookRules(contract.actor.env_var, contract.launch, commands)


# The rules as the hook script reads them (``RULES``): a wire DTO each, made by
# ``hook_rules_wire`` only and turned into JSON values by ``plain``.

@dataclass(frozen=True)
class HookCommandWire:
    command: str
    reason: str


@dataclass(frozen=True)
class HookRulesWire:
    env_var: str
    entry: str | None  # the entry script's file name, null when it is not known
    human_prefix: str
    claiming: str
    commands: tuple[HookCommandWire, ...]


def hook_rules_wire(rules: HookRules, human_prefix: str, claiming: str) -> HookRulesWire:
    """The rules of the hook in the form the script reads them.

    ``human_prefix`` is how a person's actor value starts and ``claiming`` the
    reason to print when a caller claims to be one. Each command carries the
    reason to print for it (``hand_off_reason``).
    """
    match rules.entry:
        case Launch(entry=script):
            entry: str | None = script.name
        case NoLaunch():
            entry = None
        case unknown:
            assert_never(unknown)
    return HookRulesWire(
        rules.env_var,
        entry,
        human_prefix,
        claiming,
        tuple(HookCommandWire(c.command, hand_off_reason(c.hand_off)) for c in rules.commands),
    )


_HOOK_BODY = r'''
import json
import os
import re
import shlex
import sys

@@RULES@@

ENV_VAR = RULES["env_var"]
ENTRY = RULES["entry"]  # the entry script's file name, or None
HUMAN_PREFIX = RULES["human_prefix"]  # how a person's actor value starts
COMMANDS = {c["command"]: c["reason"] for c in RULES["commands"]}  # the deny reason of each

SEPARATOR_CHARS = frozenset(";&|()\n")
# Words that may come before a command's assignments: prefixes, and the shell's
# reserved words that start a command inside a pipeline, a group or a loop.
SKIPPED_WORDS = (
    "time", "command", "exec",
    "!", "{", "if", "then", "elif", "else", "while", "until", "do",
)
# Builtins that set variables from NAME=value arguments, as export does.
SETTING_BUILTINS = ("export", "declare", "typeset", "local", "readonly")
ENV_OPTIONS_WITH_VALUE = ("-u", "-C", "-S", "--unset", "--chdir", "--split-string")
ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\+?=(.*)$", re.S)

UNREADABLE = "the hook could not read its input"
CLAIMING = RULES["claiming"]


def deny(reason):
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def tokens_of(command):
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    return list(lex)


def segments_of(tokens):
    """The commands of a line: split at the tokens made only of separator characters."""
    segments, current = [], []
    for token in tokens:
        if token and all(ch in SEPARATOR_CHARS for ch in token):
            segments.append(current)
            current = []
        else:
            current.append(token)
    segments.append(current)
    return [s for s in (uncommented(s) for s in segments) if s]


def uncommented(words):
    """The words before a comment: one that starts with # starts it, to the end of the line."""
    for i, word in enumerate(words):
        if word.startswith("#"):
            return words[:i]
    return words


def assignments(words, start):
    """The NAME=value words from ``start`` on; the list and the index after them."""
    found, i = [], start
    while i < len(words):
        match = ASSIGNMENT.match(words[i])
        if match is None:
            break
        found.append(match.groups())
        i += 1
    return found, i


def skip_env_options(words, start):
    i = start
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in ENV_OPTIONS_WITH_VALUE else 1
    return i


def assigned_in(words):
    """Every (name, value) a command line sets for its command or exports."""
    i = 0
    while i < len(words) and words[i] in SKIPPED_WORDS:
        i += 1
    found, i = assignments(words, i)
    if i < len(words):
        word = os.path.basename(words[i])
        if word == "env":
            i = skip_env_options(words, i + 1)
            more, i = assignments(words, i)
            found += more
        elif word in SETTING_BUILTINS:
            for item in words[i + 1:]:
                match = ASSIGNMENT.match(item)
                if match is not None:
                    found.append(match.groups())
    return found


def claims_a_person(words):
    for name, value in assigned_in(words):
        if name == ENV_VAR and ("$" in value or "`" in value or value.strip().startswith(HUMAN_PREFIX)):
            return True
    return False


def human_only_call(words):
    """The deny reason of the human-only command this segment runs through the entry script, or None."""
    if ENTRY is None:
        return None
    for i, word in enumerate(words):
        if os.path.basename(word) == ENTRY:
            if i + 1 < len(words) and words[i + 1] in COMMANDS:
                return COMMANDS[words[i + 1]]
            return None
    return None


def decide(event):
    """A deny for a Bash command that claims to be a person or runs a human-only command; else None."""
    if not isinstance(event, dict):
        return deny(UNREADABLE)
    if event.get("tool_name") != "Bash":
        return None
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return deny(UNREADABLE)
    command = tool_input.get("command")
    if not isinstance(command, str):
        return deny(UNREADABLE)
    # A backslash before a newline continues the line: the shell drops both.
    command = command.replace("\\\n", "")
    try:
        tokens = tokens_of(command)
    except Exception:
        if ENV_VAR in command or (ENTRY is not None and ENTRY in command):
            return deny("the command could not be read, and it mentions " + ENV_VAR + " or the app's entry script")
        return None
    for words in segments_of(tokens):
        claimed = claims_a_person(words)
        called = human_only_call(words)
        if called is not None:
            return deny(CLAIMING + " " + called if claimed else called)
        if claimed:
            return deny(CLAIMING)
    return None


def main():
    try:
        verdict = decide(json.load(sys.stdin))
        if verdict is not None:
            print(json.dumps(verdict))
    except Exception:
        print(json.dumps(deny(UNREADABLE)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def hand_off_reason(handed: HandOff) -> str:
    """The sentence the hook prints when a human-only command is run: what to do instead."""
    if isinstance(handed, PersonLine):
        what = f"hand the person this line as it is: {handed.text}"
    elif isinstance(handed, NoLaunch):
        what = "no line is available: the app was not started from its entry script"
    else:
        what = "no line is available: no command takes the transition"
    return f"this command needs a person: {what}"


def _claiming_text(contract: AppContract) -> str:
    """The sentence the hook prints when a caller claims to be a person."""
    actor = contract.actor
    return (
        f"do not claim to be a person: write {actor.env_var}={actor.ai_form} literally "
        "(a value with $ or a backtick cannot be checked); hand a step that needs a person to them."
    )


def _hook_header(contract: AppContract, rules: HookRules) -> str:
    human_prefix = actor_text(ActorKind.HUMAN, "")
    lines = [
        "#!/usr/bin/env python3",
        f"# {HOOK_FILENAME}: a Claude Code PreToolUse hook for the {contract.package} app.",
        "# Generated by the emit command of agentapp; emit it again instead of editing this.",
        "#",
        "# It denies a Bash command that:",
        f"#   1. claims to be a person: sets {rules.env_var} to a value starting with {human_prefix}",
        "#      (or to a value with $ or a backtick, which cannot be checked here);",
        "#   2. runs a command only a person may run, through the app's entry script.",
        "#",
        "# It is not a trust boundary. It reads the command text, so a caller that means to get",
        "# around it can; it stops the plain mistakes of an agent that has not been told.",
        "# It works only inside Claude Code.",
    ]
    if isinstance(rules.entry, NoLaunch):
        lines += [
            "#",
            "# The app was not started from its entry script when this was emitted, so the",
            "# entry script is not known: only check 1 is active, and check 2 is off.",
        ]
    lines += [
        "#",
        "# Install: in settings.json, under hooks.PreToolUse, add an entry with the matcher",
        '# "Bash" and a hook of type "command" whose command runs this script, for example',
        f"# python3 /path/to/{HOOK_FILENAME}",
    ]
    return "\n".join(lines) + "\n"


def render_hook(contract: AppContract) -> Rendered:
    rules = hook_rules(contract)
    wire = hook_rules_wire(rules, actor_text(ActorKind.HUMAN, ""), _claiming_text(contract))
    line = f"RULES = json.loads({json.dumps(plain(wire), sort_keys=True)!r})"
    content = _hook_header(contract, rules) + _HOOK_BODY.replace("@@RULES@@", line)
    steps = (
        f"Save this as {HOOK_FILENAME} (for example in .claude/hooks/), then add it to "
        "settings.json under hooks.PreToolUse: an entry with the matcher \"Bash\" and a hook "
        "of type \"command\" whose command runs this script, for example "
        f"python3 \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/{HOOK_FILENAME}. emit does not write "
        "settings.json. "
    )
    scope = (
        "The hook works only inside Claude Code and is not a trust boundary. "
    )
    if isinstance(rules.entry, NoLaunch):
        scope += (
            "The app was not started from its entry script, so only the check that stops a "
            "caller from claiming to be a person is active; run emit through the entry "
            "script to turn on the check for commands only a person may run. "
        )
    return Rendered(HOOK_FILENAME, content, steps + scope + TAKE_CONTENT)


# The one place the targets are named; ``TARGETS`` is derived from it.
RENDERERS: dict[str, Callable[[AppContract], Rendered]] = {
    "skill": render_skill,
    "agents": render_agents,
    "hook": render_hook,
}
TARGETS: tuple[str, ...] = tuple(RENDERERS)
