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
