---
title: Envelope and built-in commands
weight: 3
---

This page describes what every run prints and the commands every app has. The envelope is the one place an agent reads the result of a run.

## The envelope

Every run prints one JSON object on standard output: the *envelope*. The same keys are always there, in this order.

| Key | What it holds |
|---|---|
| `status` | `ok`, `refused`, `failed` or `unusable`. Read this first. |
| `command` | The command that ran. |
| `actor` | Who ran it, such as `ai:unknown` or `human:alice`. |
| `text` | What the command wrote with `self.stdout` or `print`. |
| `data` | The data the command returned. |
| `state` | The state change a run applied: the subject, and the state it left and entered. Otherwise `null`. |
| `next` | The steps that can follow. Read this first. |
| `error` | What went wrong, with `what`, `why`, `fix` and `dont`. Otherwise `null`. |
| `record` | The sequence number of the ledger record the run wrote. |

The exit code follows the status: 0 for `ok`, 1 for `refused`, the command's own return code for `failed` (1 when it gives none), and 2 for `unusable`.

A run is `refused` when the actor may not take the transition or the state does not fit it. A run is `failed` when the command raised a `CommandError`. A run is `unusable` when the ledger is missing or broken, when the actor setting has a bad form, or when the command raised any other exception. A failed run keeps the text the command wrote before it failed.

## Steps that can follow

Each entry of `next` is a transition that the state allows. It names the command that takes it and its arguments. Its `allowed` key says whether the running actor may take it.

A step that only a person may take has `needs` set to `human`. When you started the app from its entry script, the step also has `hand_off`: one line for a person to run, with the placeholders in double quotes.

```text
cd <project root> && AGENTAPP_ACTOR=human:"<name>" python3 -I <entry script> approve P-1 --reason "<reason>"
```

The person replaces each placeholder, and keeps the quotes so that a value with spaces stays one argument.

## Built-in commands

Six commands come with the framework. An app cannot replace them, and none of them changes a subject's state.

| Command | What it does |
|---|---|
| `init` | Creates the state directory of the app. Safe to repeat. |
| `status` | Lists each subject, its state and the commands allowed now. `status <subject>` shows one. |
| `guide` | Prints the app's contract: the states, the transitions, the command for each, and who may take it. |
| `schema` | Prints the JSON Schema of the envelope and the arguments of each command. |
| `audit` | Reads the ledger: `log`, `why <subject>` and `verify`. See [the ledger](../ledger). |
| `emit` | Writes the contract for an agent: `skill`, `agents` or `hook`. |

### Read the contract with guide

`guide` prints the contract in `data`. The `text` has one line per transition. Under each transition that only a person may take, it adds the line to hand to a person.

### Write the contract with emit

`emit <skill|agents|hook>` writes no file. The content is in the envelope's `data`, under `filename`, `content`, `notes` and `settings`, and `text` says where to put it. `settings` is the entry of `settings.json` that runs a hook. The value is `null` for the skill and the section. `emit` does not write `settings.json`, so you merge the entry in yourself. Take the content with `jq`:

```sh
$plan emit skill | jq -r .data.content
```

- `skill` is a Claude Code skill, `SKILL.md`.
- `agents` is a section to paste into `AGENTS.md`.
- `hook` is a standalone script, `agentapp_hook.py`, for the `PreToolUse` hook of Claude Code. It denies a Bash command that claims to be a person, or that runs a person-only command through the entry script. Do not treat it as a trust boundary; see [known limitations](../limitations).

The skill and the section tell the agent to name itself `ai:<agent name>`, list the transitions, and hand the person the line for each step only a person may take.

A hook can also add text to the agent's context. Give `--event SessionStart` or `--event UserPromptSubmit`, and name a command with `--run`:

```sh
$plan emit hook --event SessionStart --run status
```

- The command must say it only reads. Mark its class with `@for_ai(reads=True)`. It must need no arguments. The built-in `status`, `guide` and `schema` qualify, and `guide` shows `reads` on each of the app's other commands. The mark is a promise by the author. The framework does not check it.
- `--matcher` limits `SessionStart` to some sources (`startup`, `resume`, `clear`, `compact` and `fork`, joined by `|`). `UserPromptSubmit` takes no matcher.
- `--max-chars` limits the text. The default is 10000, the most Claude Code takes.
- The script runs the command from the project root as `ai:hook`. The command reads `AGENTAPP_HOOK_EVENT`, `AGENTAPP_HOOK_SESSION_ID` and `AGENTAPP_HOOK_CWD` from its environment. `SessionStart` also sets `AGENTAPP_HOOK_SOURCE`. The prompt is never passed.
- If the command fails, takes more than 8 seconds or prints no text, the script adds nothing. It writes one line to stderr and the session goes on.
- Each run of the hook adds one line to the ledger and takes the ledger lock. `UserPromptSubmit` does this for every prompt.
