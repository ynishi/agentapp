# agentapp

A prototype of a command-line framework for AI agents: the AI uses the commands, and a human approves (signs off).

Site and docs: <https://ynishi.github.io/agentapp/>

Commands are written in the shape of Django's management commands (`management/commands/<name>.py`, `class Command(BaseCommand)`, `handle()`), so an agent can write them from what it already knows. What the framework adds is its own: one JSON envelope on stdout per run, a state machine per app with transitions some of which need a human, an append-only JSONL ledger with a hash chain and a file lock, and state that is derived from the ledger and never stored.

## Status

Prototype. The framework and a sample app run end to end, but nothing here is stable. The known limitations are listed in [CONTRIBUTING.md](CONTRIBUTING.md#known-limitations-of-the-prototype); read them before relying on any of it (for example, who is acting is a claim the caller makes, not something the framework checks).

## The sample app

`python/plan/` is a small app: a plan goes through `draft`, `proposed`, `approved`, `doing` and `done`, and only a human may approve or reject a proposal.

```text
(none) -new-> draft -propose-> proposed -approve (human)-> approved -start-> doing -done-> done
                                  └-reject (human)-> draft
```

Run it from the project root (`init` creates the state directory there). The actor is set with `AGENTAPP_ACTOR` (`ai:<name>` or `human:<name>`; the default is an AI).

```sh
plan="python3 -I python/plan/manage.py"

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

`new` is given no id: the framework decides it (`P-1`, `P-2`, ...) before the command runs, and the command reads it as `self.ai.subject`.

Every run prints one JSON object, the envelope; `schema` prints its JSON Schema, and the skill that `emit skill` writes names each field and says which to read first. `guide` describes the app.

`python/plan/management/commands/hello.py` is written in Django's documented form only (no framework-specific names), to show that such a command runs unchanged; what it writes with `self.stdout` (or `print`) ends up in `text`, and a failed run keeps it.

## Writing an app

An app is a package with an entry script (`manage.py`), a machine in `machine.py` and its commands in `management/commands/`. The machine, as in `python/plan/machine.py`:

```python
MACHINE = Machine(
    (DRAFT, PROPOSED, APPROVED, DOING, FINISHED),
    (
        Transition(NEW, (), DRAFT, BOTH, keeps=(TITLE,)),
        Transition(APPROVE, (PROPOSED,), APPROVED, HUMAN_ONLY),
        # ...
    ),
    ids=Numbered("P"),
)
```

- `ids` says how a new subject gets its id: `Numbered("P")` gives `P-1`, `P-2`, ...; `GivenIds()` leaves it to the caller (the command then takes an argument for it and names it with `for_ai(subject=...)`).
- `keeps` on a `Transition` names the values its ledger record keeps: the dests of required arguments of every command tied to it.
- A command is marked with `@for_ai(transition=..., subject=...)`. While it runs, `self.ai` gives the actor, `subject` (the id of the subject it acts on), `state`, `records` and `subjects` (the ledger folded into the subjects that exist).

## Second sample: viewpoint

`python/viewpoint/` keeps review viewpoints, the things a review should check. An AI may propose and revise them; only a human decides which are in force. The title and check text live only in the ledger. While a revision waits for a human, the previous check stays in force.

```text
(none) -propose-> proposed -adopt (human)-> active -retire (human)-> retired
                     └-reject (human)-> rejected
active -revise-> revising -adopt (human)-> active (the revised check in force)
                 revising -decline (human)-> active (the previous check kept)
                 revising -retire (human)-> retired
```

`list`, `show`, `search`, `stats` and `checklist` read the viewpoints; `checklist` prints the checks in force as Markdown.

```sh
vp="python3 -I python/viewpoint/manage.py"

$vp init
$vp propose "Errors documented" --check "every public function documents its errors"
AGENTAPP_ACTOR=human:alice $vp adopt V-1 --reason "fine"
$vp status
```

## guide and emit

Two built-in commands describe an app from one source, its contract (the states, the transitions, the command that takes each one, who may take it, the commands that only read, and how to name the actor).

`guide` prints it: the data is the whole contract, and the text is one line per transition, with the line to hand a person under each transition only a person may take. In that line each placeholder is in double quotes, so a value with spaces stays one argument: `cd <project root> && AGENTAPP_ACTOR=human:"<name>" python3 -I <entry script> approve P-1 --reason "<reason>"`.

`emit <skill|agents|hook>` writes it for an agent. It writes no file: the content is in the envelope's `data` (`filename`, `content`, `notes`, `settings`), and `text` says where to put it. `settings` is the entry of `settings.json` that runs a hook (`null` for the skill and the section); `emit` does not write `settings.json`, so merge it in yourself.

```sh
$vp emit skill | jq -r .data.content     # a Claude Code skill (SKILL.md)
$vp emit agents | jq -r .data.content    # a section to paste into AGENTS.md
$vp emit hook | jq -r .data.content      # a PreToolUse hook (agentapp_hook.py)
$vp emit hook | jq .data.settings        # the entry that registers it
```

The skill and the section tell the agent to name itself `ai:<agent name>`, list the transitions, and hand the person the line for each step only a person may take. The hook is a standalone script for Claude Code (`hooks.PreToolUse`, matcher `Bash`). It denies a Bash command that claims to be a person or runs one of those commands through the entry script. It is not a trust boundary; its limits are in [CONTRIBUTING.md](CONTRIBUTING.md#known-limitations-of-the-prototype).

A hook can also put what the app knows into the agent's context. `--event SessionStart` or `--event UserPromptSubmit` writes a script that runs one command of the app and adds its text to the context:

```sh
$vp emit hook --event SessionStart --run status                    # at the start of a session
$vp emit hook --event SessionStart --run status --matcher resume   # only for these sources (startup, resume, clear, compact, fork, joined by |)
$vp emit hook --event UserPromptSubmit --run status --max-chars 2000
```

The command must say it only reads: its class carries `@for_ai(reads=True)` (from `agentapp.management.base`), and it needs no arguments. The built-ins `status`, `guide`, `schema` and `audit` say so (`audit` needs an action, so a hook cannot run it); `guide` shows `reads` on each of the app's other commands. The word is a promise by the command's author. The framework does not check that the command writes nothing but the line of the ledger that every run leaves.

When Claude Code runs the script, it runs the command from the project root as `ai:hook`, and adds the command's text to the context, cut to `--max-chars` (10000 by default, the most Claude Code takes). The command finds the event and the session in its environment: `AGENTAPP_HOOK_EVENT`, `AGENTAPP_HOOK_SESSION_ID`, `AGENTAPP_HOOK_CWD` and, for `SessionStart` only, `AGENTAPP_HOOK_SOURCE`; `AGENTAPP_ACTOR` is `ai:hook`. The prompt is never passed. If the command cannot start, takes longer than 8 seconds, fails, or prints no text, the script adds nothing, writes one line to stderr (`agentapp hook: <kind>`) and exits 0, so the session goes on.

A run of the hook is a run of a command like any other: it leaves one line in the ledger (as `ai:hook`) and takes the ledger's lock. A `UserPromptSubmit` hook leaves a line for every prompt, and if the lock is not free before the hook's timeout, the text is not added and the reason is on stderr. Two apps in one project emit files of the same name: save each under a name of its own and change the file name in its `settings` command to match.

## The Rust implementation

`rust/` is a second implementation of the same framework: a prototype crate (`publish = false`) that you vendor by path. It prints the same envelopes and writes the same ledger lines, and its tests read the same goldens. It needs a Rust toolchain that supports edition 2024.

```sh
cargo build --release --manifest-path rust/Cargo.toml     # plan, viewpoint, flow and agentapp, in rust/target/release/

plan=rust/target/release/plan                             # run from the project root, like the Python apps
$plan init
$plan new "first plan"
$plan propose P-1
AGENTAPP_ACTOR=human:alice $plan approve P-1 --reason "fine"
$plan status
```

The Python and Rust sample apps keep their state in the same place, the directory `plan` under `.agentapp`: use one of them in a project root.

An app in Rust has the layout `models`, `application`, `port`, `adapter`, `config` and a `main`. A command is a type that implements the `Command` trait (`name`, `help`, `role`, `args`, `execute`). The scaffold writes them:

```sh
rust/target/release/agentapp new todo --dir apps                          # a standalone crate in apps/todo
rust/target/release/agentapp add finish --moves Finish --dir apps/todo    # --creates T, --moves T or --reads
cargo build --manifest-path apps/todo/Cargo.toml
```

A transition of a Rust app can also name its approver, after `by [...]`: `approver Named("ai:reviewer")` lets only that actor take it, and `approver OtherThan(Propose)` lets anyone allowed take it except the actor who last took `Propose` on the subject. A refused step's next step says who to hand it to (`needs: "named actor"` or `needs: "another actor"`). The Python implementation does not have it yet.

The steps, the layout and how a Rust command differs from a Python one are on the site: <https://ynishi.github.io/agentapp/docs/rust/>.

### flow: the scripts you already have

`flow` is for a project that already has scripts and runs them by hand. Nothing is written in Rust: one file, `flow.toml` in the project root, names the steps, and each step starts a script as it is.

```toml
name = "release"
ids = "R"                                   # subjects are R-1, R-2, ...
states = ["drafted", "built", "approved", "published"]

[[step]]
name = "draft"                              # 'to' and no 'from': makes a subject
to = "drafted"
by = ["ai", "human"]
run = ["sh", "scripts/draft.sh"]

[[step]]
name = "approve"                            # no 'run': the step is only recorded
from = ["built"]
to = "approved"
by = ["human"]
```

```sh
cd rust/examples/flow-release
flow=../../target/release/flow

$flow init
$flow draft 1.2.0                           # R-1, drafted; "1.2.0" is passed to the script
$flow publish R-1                           # refused (exit 1): the script is not started, and next lists build
$flow build R-1
AGENTAPP_ACTOR=human:alice $flow approve R-1
$flow publish R-1
$flow status
```

A step that is not allowed in the subject's state, or not for this actor, is refused before its script starts. A script that ends with 0 is recorded as the transition; any other exit code is recorded as a failed run and the state stays. What the script writes to stdout is the envelope's `text`; its stderr is passed through. The script runs in the project root and reads `AGENTAPP_ACTOR`, `AGENTAPP_FLOW_STEP`, `AGENTAPP_FLOW_SUBJECT` and `AGENTAPP_FLOW_STATE`. A step with no `to` changes no state and only runs its script. `approver = { named = "human:alice" }` and `approver = { other_than = "draft" }` are the approvers above. A changed `flow.toml` leaves a record in the ledger, because its hash is part of the version a run is recorded under.

`flow` moves nothing on its own: a person or an agent takes each step. It does not stop anyone from running a script directly; it runs a script while the ledger is locked, so other runs of the same flow wait for a long step; a script that calls `flow` itself is refused; and it has no timeout and no retry. A step with no `to` is open to every actor. To pass `--help` or `-h` to a script as its first word, put `--` before it (`flow build R-1 -- --help`).

A second sample, `rust/examples/flow-post`, has scripts that do real work, in Python. A post is a file: a script checks it and fails until it is ready, an actor other than its author reviews it, a person approves it, and the publishing script refuses a file that changed after its check. Its scripts keep what they need per subject in files of their own (the hash of the checked text), because a script has no way to put a value in the ledger.

## Roadmap

Planned: a daemon for the Rust implementation that owns the ledger, so hooks and several agents reach one running process instead of each run starting a process and reading the ledger again. It would be opt-in. See [issue 11](https://github.com/ynishi/agentapp/issues/11) and the [roadmap](https://ynishi.github.io/agentapp/docs/roadmap/). Whether the Rust prototype is promoted is undecided.

## Layout

```text
python/agentapp/     the framework
python/plan/         the sample app
python/viewpoint/    the second sample app
python/tests/        tests, run with unittest
python/test.py       the test runner
rust/                a Rust prototype of the same framework (vendored by path, not published): the domain, the run, the envelope, the built-in commands, the two sample apps and the scaffold. An app has the layout `models`, `application`, `port`, `adapter`, `config`; `agentapp new <app>` writes a new one as a standalone crate and `agentapp add <command>` adds a command to it
conformance/golden/  the output the framework must give, byte for byte (read by the tests)
site/                the project site (Hugo), published to GitHub Pages
books/               requirements, decisions and verifications (whyshelf books)
.whyshelf/           the declaration of the books
```

It needs Python 3.11 or newer and the standard library only. It is not a pip package and has no install step: an entry script puts `python/` on `sys.path` itself, and everything runs with `python3 -I`.

## Running the tests

```sh
just test     # python3 -I python/test.py, then cargo test --manifest-path rust/Cargo.toml
just check    # the tests, and the checks of the books (needs whyshelf)
```

The site has its own gate, `just site-check` (needs Hugo, Go and Vale; see [site/README.md](site/README.md)). It is not part of `just check`.

## License

MIT OR Apache-2.0, at your option: see [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
