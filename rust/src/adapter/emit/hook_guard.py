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
