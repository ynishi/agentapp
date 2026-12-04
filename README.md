# agentapp

A prototype of a command-line framework for AI agents: the AI uses the commands, and a human approves (signs off).

Commands are written in the shape of Django's management commands (`management/commands/<name>.py`, `class Command(BaseCommand)`, `handle()`), so an agent can write them from what it already knows. What the framework adds is its own: one JSON envelope on stdout per run, a state machine per app with transitions some of which need a human, an append-only JSONL ledger with a hash chain and a file lock, and state that is derived from the ledger and never stored.

## Status

Prototype. The framework and a sample app run end to end, but nothing here is stable. The known limitations are listed in [CONTRIBUTING.md](CONTRIBUTING.md#known-limitations-of-the-prototype); read them before relying on any of it (for example, who is acting is a claim the caller makes, not something the framework checks).

## The sample app

`pylib/plan/` is a small app: a plan goes through `draft`, `proposed`, `approved`, `doing` and `done`, and only a human may approve or reject a proposal.

```text
(none) -new-> draft -propose-> proposed -approve (human)-> approved -start-> doing -done-> done
                                  └-reject (human)-> draft
```

Run it from the project root (`init` creates the state directory there). The actor is set with `AGENTAPP_ACTOR` (`ai:<name>` or `human:<name>`; the default is an AI).

```sh
plan="python3 -I pylib/plan/manage.py"

$plan init
$plan new "first plan"                                   # P-1, draft
$plan propose P-1                                        # proposed
$plan approve P-1 --reason "fine"                        # refused (exit 1): an AI cannot approve
AGENTAPP_ACTOR=human:alice $plan approve P-1 --reason "fine"
$plan start P-1
$plan done P-1
$plan status                                             # every plan, its state, what is allowed
$plan audit why P-1                                      # who took each step
$plan audit verify                                       # the ledger's hash chain holds
$plan --help
```

Every run prints one JSON object: `status` (`ok`, `refused`, `failed`, `unusable`), the `actor`, the command's `text` and `data`, the `state` change, the `next` steps (with `allowed` and, for a step that needs a person, `needs`), an `error` with `fix` and `dont`, and the `record` number in the ledger. `guide` and `schema` describe the app and the envelope.

`pylib/plan/management/commands/hello.py` is written in Django's documented form only (no framework-specific names), to show that such a command runs unchanged; what it writes with `self.stdout` ends up in `text`.

## Second sample: viewpoint

`pylib/viewpoint/` keeps review viewpoints, the things a review should check. An AI may propose and revise them; only a human decides which are in force. The title and check text live only in the ledger. While a revision waits for a human, the previous check stays in force.

```text
(none) -propose-> proposed -adopt (human)-> active -retire (human)-> retired
                     └-reject (human)-> rejected
active -revise-> revising -adopt (human)-> active (the revised check in force)
                 revising -decline (human)-> active (the previous check kept)
                 revising -retire (human)-> retired
```

`list`, `show`, `search`, `stats` and `checklist` read the viewpoints; `checklist` prints the checks in force as Markdown.

```sh
vp="python3 -I pylib/viewpoint/manage.py"

$vp init
$vp propose "Errors documented" --check "every public function documents its errors"
AGENTAPP_ACTOR=human:alice $vp adopt V-1 --reason "fine"
$vp status
```

## guide and emit

Two built-in commands describe an app from one source, its contract (the states, the transitions, the command that takes each one, who may take it, the commands that only read, and how to name the actor).

`guide` prints it: the data is the whole contract, and the text is one line per transition, with the line to hand a person under each transition only a person may take.

`emit <skill|agents|hook>` writes it for an agent. It writes no file: the content is in the envelope's `data` (`filename`, `content`, `notes`), and `text` says where to put it.

```sh
$vp emit skill | jq -r .data.content     # a Claude Code skill (SKILL.md)
$vp emit agents | jq -r .data.content    # a section to paste into AGENTS.md
$vp emit hook | jq -r .data.content      # a PreToolUse hook (agentapp_hook.py)
```

The skill and the section tell the agent to name itself `ai:<agent name>`, list the transitions, and hand the person the line for each step only a person may take. The hook is a standalone script for Claude Code (`settings.json`, `hooks.PreToolUse`, matcher `Bash`; `emit` does not write `settings.json`). It denies a Bash command that claims to be a person or runs one of those commands through the entry script. It is not a trust boundary; its limits are in [CONTRIBUTING.md](CONTRIBUTING.md#known-limitations-of-the-prototype).

## Layout

```text
pylib/agentapp/   the framework
pylib/plan/       the sample app
pylib/viewpoint/  the second sample app
pylib/tests/      tests, run with unittest
scripts/test.py   the test runner
books/            requirements, decisions and verifications (whyshelf books)
.whyshelf/        the declaration of the books
```

It needs Python 3.11 or newer and the standard library only. It is not a pip package and has no install step: an entry script puts `pylib/` on `sys.path` itself, and everything runs with `python3 -I`.

## Running the tests

```sh
just test     # python3 -I scripts/test.py
just check    # the tests, and the checks of the books (needs whyshelf)
```

## License

MIT OR Apache-2.0, at your option: see [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
