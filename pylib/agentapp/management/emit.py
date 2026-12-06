"""emit: what an app offers, written for the agent that will use it (skill, AGENTS.md, hook).

Everything here is pure: it reads an ``AppContract`` and returns text. It does
not touch the file system, the environment or the clock, and it writes nothing;
the ``emit`` built-in only prints what this module renders.

Three targets, one source:

- ``render_skill``: a Claude Code skill (``SKILL.md``).
- ``render_agents``: a section to paste into ``AGENTS.md``.
- ``render_hook``: a Claude Code hook, a standalone Python script. It is one of
  two kinds. The guard (``PreToolUse``) is a check; the context hook
  (``SessionStart`` or ``UserPromptSubmit``) runs a read command of the app and
  adds its text to the agent's context.

The skill and the section share one body (``_body``). The guard's rules come
from ``hook_rules`` (which commands only a person may run, where the entry
script is), and the context hook's from ``Context`` (which command to run, where
and how long). Each script decides on its own, with the standard library only,
when Claude Code runs it.

Which kind of thing to emit, from which options, is decided once, by
``emit_request``: it answers an ``EmitRequest`` or an ``EmitProblem``, and
``problem_info`` words the problem. A ``Rendered`` also carries the fragment of
``settings.json`` that registers the script (``settings``).
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from enum import Enum
from typing import assert_never

from agentapp.domain.actor import ActorKind, actor_text
from agentapp.domain.outcome import ErrorInfo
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
    NeedsArguments,
    NoLaunch,
    NoSuchCommand,
    NotDeclaredReads,
    NotReadable,
    OptionParam,
    PersonLine,
    Positional,
    ReadCommand,
    TransitionEntry,
    Who,
    read_command,
    slot_text,
    word_text,
)
from agentapp.management.envelope import FieldNote, envelope_fields

SKILL_NAME_MAX = 64
SKILL_DESCRIPTION_MAX = 1024
HOOK_FILENAME = "agentapp_hook.py"  # the guard's; a context hook's name comes from its event

# The context hook. ``HOOK_TIMEOUT`` is how long its script waits for the read
# command (seconds); the timeout in ``settings.json`` is a little longer, so
# the script ends first and says why. Both come from here.
HOOK_TIMEOUT = 8
SETTINGS_TIMEOUT = HOOK_TIMEOUT + 2
# Claude Code caps what a hook adds to the context at 10000 characters.
DEFAULT_MAX_CHARS = 10000
TRUNCATED = "\n[truncated]"
MIN_MAX_CHARS = len(TRUNCATED) + 1  # room for the cut-off mark and one character of the text
HOOK_ACTOR_NAME = "hook"  # the name a context hook runs the read command as: ``ai:hook``
GUARD_MATCHER = "Bash"  # the tool the guard looks at

TAKE_CONTENT = (
    "emit prints one JSON envelope and writes no file; take the content of the file "
    "from it with `jq -r .data.content`."
)


# What the settings fragment is: where Claude Code is told to run the script.

@dataclass(frozen=True)
class SettingsFragment:
    """The ``hooks`` entry of ``settings.json`` that runs a script.

    ``matcher`` is ``None`` when the entry has none (the event takes none, or
    every source is wanted).
    """

    event: str
    matcher: str | None
    command: str
    timeout: int


@dataclass(frozen=True)
class NoSettings:
    """The thing emitted is not a hook, so there is nothing to register."""


@dataclass(frozen=True)
class Rendered:
    """One thing emitted: the name to save it under, its text, where it goes, and
    how ``settings.json`` is told about it."""

    filename: str
    content: str
    notes: str
    settings: SettingsFragment | NoSettings


def _settings_command(filename: str) -> str:
    return f'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/{filename}'


SAME_NAME = (
    "A project with more than one agentapp app has the same file name from each: save each "
    "under a name of its own and change the file name in the command of its settings entry to match. "
)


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
    return Rendered("SKILL.md", head + _body(contract), notes, NoSettings())


def render_agents(contract: AppContract) -> Rendered:
    content = f"## {contract.package}\n\n{_body(contract)}"
    notes = (
        f"Paste this section into the AGENTS.md of the project that uses the {contract.package} "
        f"app; it starts with its own `## {contract.package}` heading. {TAKE_CONTENT}"
    )
    return Rendered("AGENTS-section.md", content, notes, NoSettings())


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
            "hookEventName": "@@EVENT@@",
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
    if event.get("tool_name") != "@@TOOL@@":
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
        f"# {HOOK_FILENAME}: a Claude Code {HookEventName.PRE_TOOL_USE.value} hook for the {contract.package} app.",
        "# Generated by the emit command of agentapp; emit it again instead of editing this.",
        "#",
        f"# It denies a {GUARD_MATCHER} command that:",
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
        f"# Install: in settings.json, under hooks.{HookEventName.PRE_TOOL_USE.value}, add an entry with the matcher",
        f'# "{GUARD_MATCHER}" and a hook of type "command" whose command runs this script, for example',
        f"# python3 /path/to/{HOOK_FILENAME}",
    ]
    return "\n".join(lines) + "\n"


def _render_guard(contract: AppContract) -> Rendered:
    rules = hook_rules(contract)
    wire = hook_rules_wire(rules, actor_text(ActorKind.HUMAN, ""), _claiming_text(contract))
    line = f"RULES = json.loads({json.dumps(plain(wire), sort_keys=True)!r})"
    body = (
        _HOOK_BODY.replace("@@RULES@@", line)
        .replace("@@EVENT@@", HookEventName.PRE_TOOL_USE.value)
        .replace("@@TOOL@@", GUARD_MATCHER)
    )
    content = _hook_header(contract, rules) + body
    steps = (
        f"Save this as {HOOK_FILENAME} (for example in .claude/hooks/), then merge `settings` "
        "of this envelope's data into the hooks of settings.json: it is the entry that runs "
        f"this script under hooks.{HookEventName.PRE_TOOL_USE.value}, for the tool "
        f"{GUARD_MATCHER}. emit does not write "
        f"settings.json. {SAME_NAME}"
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
    settings = SettingsFragment(
        HookEventName.PRE_TOOL_USE.value, GUARD_MATCHER, _settings_command(HOOK_FILENAME),
        SETTINGS_TIMEOUT,
    )
    return Rendered(HOOK_FILENAME, content, steps + scope + TAKE_CONTENT, settings)


# The context hook: a script that runs a read command and adds its text to the context.

@dataclass(frozen=True)
class ContextRulesWire:
    """The context hook's rules as its script reads them (``RULES``).

    ``argv`` is the whole command to run (the interpreter, the entry script, the
    read command), so the script knows no form of its own. ``actor_env`` and
    ``actor`` are the variable and the value that name the hook as the caller.
    """

    event: str
    argv: tuple[str, ...]
    root: str
    max_chars: int
    timeout: int
    passes_source: bool
    truncated: str
    actor_env: str
    actor: str


def context_rules_wire(contract: AppContract, context: Context) -> ContextRulesWire:
    return ContextRulesWire(
        event_name(context.on),
        (*HAND_OFF_PREFIX, str(context.launch.entry), context.read.line.name),
        str(context.launch.root),
        context.max_chars,
        HOOK_TIMEOUT,
        passes_source(context.on),
        TRUNCATED,
        contract.actor.env_var,
        actor_text(ActorKind.AI, HOOK_ACTOR_NAME),
    )


_CONTEXT_BODY = r'''
import json
import os
import subprocess
import sys

@@RULES@@

EVENT = RULES["event"]
ARGV = RULES["argv"]  # the read command, as one command line
ROOT = RULES["root"]  # where to run it
MAX_CHARS = RULES["max_chars"]
TIMEOUT = RULES["timeout"]  # seconds to wait for it
PASSES_SOURCE = RULES["passes_source"]  # whether the input's "source" goes to the command
TRUNCATED = RULES["truncated"]  # the end of a text that was cut
ACTOR_ENV = RULES["actor_env"]
ACTOR = RULES["actor"]

DETAIL_MAX = 200


def one_line(text):
    return " ".join(text.split())[:DETAIL_MAX]


def failure(kind, detail=""):
    return kind + ": " + detail if detail else kind


def read_input():
    """The JSON object Claude Code sends on stdin, or None."""
    try:
        event = json.load(sys.stdin)
    except Exception:
        return None
    return event if isinstance(event, dict) else None


def environment(event):
    """The environment of the command: ours, the caller named as the hook, and what the event tells.

    The prompt is not passed.
    """
    # Nothing of another hook's event is passed on: only what this event tells.
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTAPP_HOOK_")}
    env[ACTOR_ENV] = ACTOR
    env["AGENTAPP_HOOK_EVENT"] = EVENT
    passed = [("AGENTAPP_HOOK_SESSION_ID", "session_id"), ("AGENTAPP_HOOK_CWD", "cwd")]
    if PASSES_SOURCE:
        passed.append(("AGENTAPP_HOOK_SOURCE", "source"))
    for name, key in passed:
        value = event.get(key)
        if isinstance(value, str):
            env[name] = value
    return env


def error_what(envelope):
    error = envelope.get("error")
    what = error.get("what") if isinstance(error, dict) else None
    return one_line(what) if isinstance(what, str) else ""


def context_of(event):
    """``(text, None)`` when there is text to add to the context, else ``(None, why)``.

    ``why`` is the kind of failure, and after a colon what is known of it.
    """
    try:
        done = subprocess.run(
            ARGV, cwd=ROOT, env=environment(event), stdin=subprocess.DEVNULL,
            capture_output=True, timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None, failure("timed out", "after %s seconds" % TIMEOUT)
    except OSError as exc:
        return None, failure("could not start", one_line(str(exc)))
    try:
        envelope = json.loads(done.stdout.decode("utf-8", "replace"))
    except ValueError:
        envelope = None
    is_envelope = (
        isinstance(envelope, dict)
        and isinstance(envelope.get("status"), str)
        and isinstance(envelope.get("text"), str)
    )
    # A run that is not ok exits non-zero and still prints its envelope: say
    # what the envelope says before falling back to the exit code.
    if is_envelope and envelope["status"] != "ok":
        return None, failure("status " + envelope["status"], error_what(envelope))
    if done.returncode != 0:
        return None, failure(
            "exit %d" % done.returncode, one_line(done.stderr.decode("utf-8", "replace"))
        )
    if not is_envelope:
        return None, "not an envelope"
    text = envelope["text"]
    if not text.strip():
        return None, "empty text"
    if len(text) > MAX_CHARS:
        text = text[: MAX_CHARS - len(TRUNCATED)] + TRUNCATED
    return text, None


def say(line):
    sys.stderr.write("agentapp hook: " + line + "\n")


def main():
    try:
        event = read_input()
        if event is None:
            say("unreadable input")
            return 0
        text, why = context_of(event)
        if text is None:
            say(why)
            return 0
        print(json.dumps({"hookSpecificOutput": {"hookEventName": EVENT, "additionalContext": text}}))
    except Exception as exc:
        say("error: " + type(exc).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def _context_filename(on: ContextEvent) -> str:
    return f"agentapp_{event_name(on).lower()}_hook.py"


def _context_header(contract: AppContract, context: Context, filename: str) -> str:
    event = event_name(context.on)
    lines = [
        "#!/usr/bin/env python3",
        f"# {filename}: a Claude Code {event} hook for the {contract.package} app.",
        "# Generated by the emit command of agentapp; emit it again instead of editing this.",
        "# The limit on the text it adds is changed with --max-chars, not here.",
        "#",
        f"# When Claude Code runs it, it runs the read command `{context.read.line.name}` of the app",
        f"# as {actor_text(ActorKind.AI, HOOK_ACTOR_NAME)} and adds the command's text to the context. If anything goes",
        "# wrong it adds nothing, writes one line to stderr (agentapp hook: <kind>) and exits 0,",
        "# so the session goes on.",
        "#",
        "# The command gets the event, the session id and the working directory in",
        "# AGENTAPP_HOOK_EVENT, AGENTAPP_HOOK_SESSION_ID and AGENTAPP_HOOK_CWD",
    ]
    if passes_source(context.on):
        lines.append("# and the source of the session in AGENTAPP_HOOK_SOURCE.")
    else:
        lines.append("# (never the prompt).")
    lines += [
        "# Like any run of a command, each run adds one line to the app's ledger, under its lock.",
        "#",
        "# Install: merge the `settings` that emit printed into the hooks of settings.json.",
    ]
    return "\n".join(lines) + "\n"


def render_context_hook(contract: AppContract, context: Context) -> Rendered:
    filename = _context_filename(context.on)
    wire = context_rules_wire(contract, context)
    line = f"RULES = json.loads({json.dumps(plain(wire), sort_keys=True)!r})"
    content = _context_header(contract, context, filename) + _CONTEXT_BODY.replace("@@RULES@@", line)
    event = event_name(context.on)
    matcher = matcher_text(context.on)
    when = event if matcher is None else f"{event} (matcher {matcher})"
    notes = (
        f"Save this as {filename} (for example in .claude/hooks/), then merge `settings` of "
        "this envelope's data into the hooks of settings.json: it is the entry that runs this "
        f"script on {when}. emit does not write settings.json. {SAME_NAME}"
        f"Two {event} hooks of one app (another --run or --matcher) also share the file name "
        f"{filename}: save the second under another name in the same way. "
        f"When it runs, the script runs `{context.read.line.name}` from {context.launch.root} as "
        f"{actor_text(ActorKind.AI, HOOK_ACTOR_NAME)} and adds its text to the context, cut to "
        f"{context.max_chars} characters; if anything goes wrong it adds nothing and says why on "
        "stderr. Each run is recorded in the app's ledger like any other run and takes its "
        f"lock, so a {HookEventName.USER_PROMPT_SUBMIT.value} hook adds a line for every prompt. "
        "The project root and the entry script are written into the script as absolute paths "
        "of this machine: emit it again on each checkout instead of sharing it. "
    )
    settings = SettingsFragment(
        event, matcher, _settings_command(filename), SETTINGS_TIMEOUT
    )
    return Rendered(filename, content, notes + TAKE_CONTENT, settings)


def render_hook(contract: AppContract, target: Guard | Context) -> Rendered:
    """The guard (``PreToolUse``) or a context hook (``SessionStart``, ``UserPromptSubmit``)."""
    match target:
        case Guard():
            return _render_guard(contract)
        case Context():
            return render_context_hook(contract, target)
        case unknown:
            assert_never(unknown)


# What is asked of emit, and the one place that decides it from the options.

class Target(Enum):
    SKILL = "skill"
    AGENTS = "agents"
    HOOK = "hook"


class HookEventName(Enum):
    PRE_TOOL_USE = "PreToolUse"
    SESSION_START = "SessionStart"
    USER_PROMPT_SUBMIT = "UserPromptSubmit"


class SessionSource(Enum):
    """How a session started: the values of a ``SessionStart`` matcher."""

    STARTUP = "startup"
    RESUME = "resume"
    CLEAR = "clear"
    COMPACT = "compact"
    FORK = "fork"


# The command line's choices are the values, as strings: ``CommandSpec`` keeps
# ``str(choice)``, which for an Enum member is not its value.
TARGETS: tuple[str, ...] = tuple(t.value for t in Target)
EVENTS: tuple[str, ...] = tuple(e.value for e in HookEventName)


@dataclass(frozen=True)
class AnySource:
    """The hook runs for every source."""


@dataclass(frozen=True)
class Sources:
    """The hook runs for some of the sources: at least one, not all (that is ``AnySource``)."""

    members: frozenset[SessionSource]

    def __post_init__(self) -> None:
        if not self.members or self.members == frozenset(SessionSource):
            raise ValueError("Sources holds some of the sources, not none and not all (that is AnySource)")


SessionSources = AnySource | Sources


@dataclass(frozen=True)
class SessionStartOn:
    sources: SessionSources


@dataclass(frozen=True)
class PromptSubmit:
    """Runs on every prompt: the event takes no matcher."""


ContextEvent = SessionStartOn | PromptSubmit


def event_name(on: ContextEvent) -> str:
    """Claude Code's name of the event (``hookEventName``)."""
    match on:
        case SessionStartOn():
            return HookEventName.SESSION_START.value
        case PromptSubmit():
            return HookEventName.USER_PROMPT_SUBMIT.value
        case unknown:
            assert_never(unknown)


def matcher_text(on: ContextEvent) -> str | None:
    """The matcher of the settings entry: ``None`` for none; else the sources, in name order, joined by ``|``."""
    match on:
        case SessionStartOn(sources=AnySource()) | PromptSubmit():
            return None
        case SessionStartOn(sources=Sources(members=members)):
            return "|".join(sorted(s.value for s in members))
        case unknown:
            assert_never(unknown)


def passes_source(on: ContextEvent) -> bool:
    """Whether the command is told the source of the session."""
    match on:
        case SessionStartOn():
            return True
        case PromptSubmit():
            return False
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class SkillRequest:
    pass


@dataclass(frozen=True)
class AgentsRequest:
    pass


@dataclass(frozen=True)
class Guard:
    """The ``PreToolUse`` hook that checks Bash commands."""


@dataclass(frozen=True)
class Context:
    """A hook that runs ``read`` from ``launch`` and adds its text to the context, cut to ``max_chars``."""

    on: ContextEvent
    read: ReadCommand
    launch: Launch
    max_chars: int


EmitRequest = SkillRequest | AgentsRequest | Guard | Context


# Why a request cannot be made. Each is one row of the problems ``emit_request`` finds.

@dataclass(frozen=True)
class HookOptionWithoutHook:
    target: Target
    options: tuple[str, ...]


@dataclass(frozen=True)
class GuardTakesNoOptions:
    options: tuple[str, ...]


@dataclass(frozen=True)
class ContextNeedsRun:
    event: str


@dataclass(frozen=True)
class CannotRun:
    why: NotReadable


@dataclass(frozen=True)
class NoLaunchForContext:
    pass


@dataclass(frozen=True)
class PromptTakesNoMatcher:
    pass


@dataclass(frozen=True)
class BadSessionMatcher:
    matcher: str


@dataclass(frozen=True)
class MaxCharsTooSmall:
    max_chars: int


@dataclass(frozen=True)
class NotAChoice:
    """A target or an event that is not one of the choices: the command line
    stops it first, so it comes only from code that calls the command."""

    option: str
    value: str
    choices: tuple[str, ...]


EmitProblem = (
    NotAChoice
    | HookOptionWithoutHook
    | GuardTakesNoOptions
    | ContextNeedsRun
    | CannotRun
    | NoLaunchForContext
    | PromptTakesNoMatcher
    | BadSessionMatcher
    | MaxCharsTooSmall
)


def _named(*options: tuple[str, object | None]) -> tuple[str, ...]:
    """The flags of the options that were given."""
    return tuple(flag for flag, value in options if value is not None)


def _session_start_on(matcher: str | None) -> SessionStartOn | BadSessionMatcher:
    """The sources a ``SessionStart`` matcher names, parsed once; none, or all of them, is any."""
    if matcher is None:
        return SessionStartOn(AnySource())
    try:
        members = frozenset(SessionSource(part) for part in matcher.split("|"))
    except ValueError:
        return BadSessionMatcher(matcher)
    if members == frozenset(SessionSource):
        return SessionStartOn(AnySource())
    return SessionStartOn(Sources(members))


def emit_request(
    contract: AppContract,
    target: str,
    event: str | None,
    run: str | None,
    matcher: str | None,
    max_chars: int | None,
) -> EmitRequest | EmitProblem:
    """What to emit for the options of the command line, or why it cannot be made.

    This is the one place that decides it. Every option is ``None`` when it was
    not given, so a given one is told from a default; the defaults are put in
    here. ``target`` and ``event`` are the strings of the command line, parsed
    here once. Problems are found in this order: an option for another kind of
    thing, the matcher, the command to run, where the app was started, the limit.
    """
    if target not in TARGETS:
        return NotAChoice("target", target, TARGETS)
    if event is not None and event not in EVENTS:
        return NotAChoice("--event", event, EVENTS)
    kind = Target(target)
    given = _named(
        ("--event", event), ("--run", run), ("--matcher", matcher), ("--max-chars", max_chars)
    )
    match kind:
        case Target.SKILL:
            return HookOptionWithoutHook(kind, given) if given else SkillRequest()
        case Target.AGENTS:
            return HookOptionWithoutHook(kind, given) if given else AgentsRequest()
        case Target.HOOK:
            return _hook_request(contract, event, run, matcher, max_chars)
        case unknown:
            assert_never(unknown)


def _hook_request(
    contract: AppContract,
    event: str | None,
    run: str | None,
    matcher: str | None,
    max_chars: int | None,
) -> Guard | Context | EmitProblem:
    name = HookEventName.PRE_TOOL_USE if event is None else HookEventName(event)
    on: SessionStartOn | PromptSubmit | BadSessionMatcher | PromptTakesNoMatcher
    match name:
        case HookEventName.PRE_TOOL_USE:
            given = _named(("--run", run), ("--matcher", matcher), ("--max-chars", max_chars))
            return GuardTakesNoOptions(given) if given else Guard()
        case HookEventName.SESSION_START:
            on = _session_start_on(matcher)
        case HookEventName.USER_PROMPT_SUBMIT:
            on = PromptSubmit() if matcher is None else PromptTakesNoMatcher()
        case unknown:
            assert_never(unknown)
    match on:
        case BadSessionMatcher() | PromptTakesNoMatcher() as problem:
            return problem
        case SessionStartOn() | PromptSubmit():
            return _context_request(contract, on, run, max_chars)
        case unknown:
            assert_never(unknown)


def _context_request(
    contract: AppContract, on: ContextEvent, run: str | None, max_chars: int | None
) -> Context | EmitProblem:
    if run is None:
        return ContextNeedsRun(event_name(on))
    read = read_command(contract, run)
    match read:
        case ReadCommand():
            pass
        case NoSuchCommand() | NotDeclaredReads() | NeedsArguments():
            return CannotRun(read)
        case unknown:
            assert_never(unknown)
    match contract.launch:
        case Launch() as launch:
            pass
        case NoLaunch():
            return NoLaunchForContext()
        case unknown:
            assert_never(unknown)
    limit = DEFAULT_MAX_CHARS if max_chars is None else max_chars
    if limit < MIN_MAX_CHARS:
        return MaxCharsTooSmall(limit)
    return Context(on, read, launch, limit)


def problem_info(problem: EmitProblem) -> ErrorInfo:
    """The words for a problem: what it is, why, and how to fix it. The one place they are written."""
    match problem:
        case NotAChoice(option=option, value=value, choices=choices):
            return ErrorInfo(
                f"{option} {value!r} is not one of the choices",
                f"it is one of {_listed(list(choices))}",
                f"give one of {_listed(list(choices))}",
            )
        case HookOptionWithoutHook(target=target, options=options):
            return ErrorInfo(
                f"emit {target.value} takes no {_listed(list(options))}",
                "those options are for a hook",
                f"leave them out, or emit a hook: emit hook --event {HookEventName.SESSION_START.value} --run <command>",
            )
        case GuardTakesNoOptions(options=options):
            return ErrorInfo(
                f"the {HookEventName.PRE_TOOL_USE.value} hook takes no {_listed(list(options))}",
                f"it checks {GUARD_MATCHER} commands and runs no command of the app",
                f"leave them out, or choose --event {HookEventName.SESSION_START.value} "
                f"or --event {HookEventName.USER_PROMPT_SUBMIT.value}",
            )
        case ContextNeedsRun(event=event):
            return ErrorInfo(
                f"a {event} hook needs --run",
                "it adds the text of one read command to the context, and none was named",
                f"name a command that only reads and takes no arguments, for example "
                f"--event {event} --run status",
            )
        case CannotRun(why=NoSuchCommand(name=name)):
            return ErrorInfo(
                f"a hook cannot run '{name}'",
                "neither the app nor the built-in commands that only read have a command of that name",
                "name one of them: the commands of the app that only read have reads true in guide",
            )
        case CannotRun(why=NotDeclaredReads(name=name)):
            return ErrorInfo(
                f"a hook cannot run '{name}'",
                "the command does not say it only reads",
                "if it only reads, mark its class @for_ai(reads=True) (for_ai is in "
                "agentapp.management.base); otherwise name another command",
            )
        case CannotRun(why=NeedsArguments(name=name, params=params)):
            return ErrorInfo(
                f"a hook cannot run '{name}'",
                f"it needs {_listed(list(params))}, and a hook gives a command no arguments",
                "name a read command that needs no arguments, or write one",
            )
        case NoLaunchForContext():
            return ErrorInfo(
                "a context hook cannot be made without the entry script",
                "the hook runs the app from its project root through its entry script, and "
                "this run was not started from it",
                "run emit through the app's entry script, from the project root",
            )
        case PromptTakesNoMatcher():
            return ErrorInfo(
                f"a {HookEventName.USER_PROMPT_SUBMIT.value} hook takes no --matcher",
                "Claude Code runs it for every prompt",
                "leave --matcher out",
            )
        case BadSessionMatcher(matcher=matcher):
            example = f"{SessionSource.STARTUP.value}|{SessionSource.RESUME.value}"
            return ErrorInfo(
                f"--matcher {matcher!r} is not a list of session sources",
                f"for {HookEventName.SESSION_START.value} it is some of "
                f"{_listed([s.value for s in SessionSource])}, joined by |",
                f"for example --matcher '{example}'",
            )
        case MaxCharsTooSmall(max_chars=limit):
            return ErrorInfo(
                f"--max-chars {limit} is too small",
                f"a text that is cut ends with a mark of {len(TRUNCATED)} characters, so the "
                f"limit is at least {MIN_MAX_CHARS}",
                f"give {MIN_MAX_CHARS} or more (the default is {DEFAULT_MAX_CHARS})",
            )
        case unknown:
            assert_never(unknown)
