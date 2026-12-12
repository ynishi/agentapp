---
title: Run your scripts with flow
weight: 7
---

This page shows how to put the scripts a project already has behind a state machine with `flow`, a program of the [Rust implementation](../rust). You write one file and no code.

## What flow is for

A project often has a script for each of its steps, such as build, sign off, and publish. People run them by hand, or an agent runs them from a written procedure. Nothing then stops a step that runs too early, and nothing records who ran it.

`flow` reads one file, `flow.toml`, in the project root. The file names the steps. For each step it says which script to start, in which states, and who may take it. `flow <step>` then does three things:

- It refuses a step that the state does not allow, or that is not for the actor. The actor is the AI or the person who runs the command. The script does not start.
- It starts the script of a step that is allowed, and records the result in the [ledger](../ledger).
- It prints one [envelope](../envelope), which lists the steps that are allowed next.

`flow` uses the same state machine, ledger, envelope and built-in commands as every agentapp app. The state machine says which step may run in which state. Read the [known limitations](../limitations) first. They apply to `flow` too.

## Build the program

Run this from the root of a checkout of the repository:

```sh
cargo build --release --manifest-path rust/Cargo.toml
```

The program is `rust/target/release/flow`. You run it from the root of your project, the directory that holds `flow.toml`.

## Write the flow file

The sample in `rust/examples/flow-release` has four scripts and this file:

```toml
name = "release"
summary = "Release steps: an agent prepares a release, and a person signs it off."
ids = "R"
states = ["drafted", "built", "approved", "published"]

[[step]]
name = "draft"
help = "Start a release (the words after it are passed to the script)."
to = "drafted"
by = ["ai", "human"]
run = ["sh", "scripts/draft.sh"]

[[step]]
name = "build"
help = "Build a drafted release."
from = ["drafted"]
to = "built"
by = ["ai", "human"]
run = ["sh", "scripts/build.sh"]

[[step]]
name = "approve"
help = "Sign off a built release (a human decides)."
from = ["built"]
to = "approved"
by = ["human"]

[[step]]
name = "publish"
help = "Publish an approved release."
from = ["approved"]
to = "published"
by = ["ai", "human"]
run = ["sh", "scripts/publish.sh"]

[[step]]
name = "lint"
help = "Check the scripts; changes no state."
run = ["sh", "scripts/lint.sh"]
```

The top of the file describes the flow:

| Key | What it gives |
|---|---|
| `name` | The name of the flow. `flow` keeps its state in the directory of this name under `.agentapp`. |
| `summary` | One sentence on what the flow is for. You can leave it out. |
| `ids` | The prefix of the ids. A subject is one thing that goes through the states, here a release: `R-1`, `R-2`. |
| `states` | The states a subject can be in. |

Each `[[step]]` describes one step:

| Key | What it gives |
|---|---|
| `name` | The name of the step. You run it as `flow <name>`. |
| `help` | What the step does, in one sentence. You can leave it out. |
| `from` | The states in which the step is allowed. |
| `to` | The state the step leads to. |
| `by` | The kinds of actor that may take the step: `"ai"`, `"human"`, or both. |
| `approver` | A narrower rule on who may take the step. You can leave it out. |
| `run` | The program to start, as a list of words, or as one word for a file that runs as it is. |

`from` and `to` decide the kind of step:

| The step has | What it does |
|---|---|
| `to` and no `from` | It creates a subject in the state `to`. `flow` gives the subject its id. |
| `from` and `to` | It moves a subject. You give the id of the subject after the name of the step. |
| neither | It changes no state. `flow` runs the script and records the run. Every actor may take it. |

A step with `to` needs `by`. A step with no `run` starts nothing, and `flow` only records it. The step `approve` in the sample is one: a person signs off, and no script runs.

`approver` works as in [who approves a step](../rust#who-approves-a-step). Write `approver = { named = "human:alice" }` for one actor. Write `approver = { other_than = "draft" }` for any actor other than the one who took `draft`.

`flow` checks the file each time it starts. It stops with a message in three cases:

- A step names a state that is not in `states`.
- Two steps have the same name.
- The file has a key that `flow` does not know.

## Walk through the sample

{{% steps %}}

### Go to the sample and name the program

```sh
cd rust/examples/flow-release
flow=../../target/release/flow
```

### Create the state

```sh
$flow init
```

`init` makes the state directory `release` under `.agentapp`, with an empty ledger.

### Start a release

```sh
$flow draft 1.2.0
```

`flow` creates the subject `R-1` in `drafted` and starts `scripts/draft.sh` with the argument `1.2.0`. The `text` of the envelope holds what the script wrote to standard output.

### Try a step too early

```sh
$flow publish R-1
```

`flow` refuses the run with exit status 1, because `R-1` is in `drafted`. The script does not start. The `next` list of the envelope names `build R-1`.

### Build, approve, and publish

```sh
$flow build R-1
AGENTAPP_ACTOR=human:alice $flow approve R-1
$flow publish R-1
```

Each step moves `R-1` to the next state. Without `AGENTAPP_ACTOR`, the actor is an AI, and `flow` refuses `approve`. The envelope then holds a line to hand to a person.

### Read the state and the ledger

```sh
$flow status
$flow audit why R-1
```

`status` lists each subject, its state and the steps allowed now. `audit why R-1` lists the steps that brought `R-1` to its state, with the actor of each.

{{% /steps %}}

## What a script gets and what flow records

`flow` starts the program with no shell, in the project root. It passes the words after the step, and after the id of the subject, to the program as they are. Two cases differ. `--help` or `-h` as the first of those words shows the usage of the step. A `--` as the first of them is dropped, so `flow build R-1 -- --help` passes `--help` to the script.

The script reads these variables from its environment:

| Variable | Its value |
|---|---|
| `AGENTAPP_ACTOR` | The actor that takes the step, such as `ai:bot`. |
| `AGENTAPP_FLOW_STEP` | The name of the step. |
| `AGENTAPP_FLOW_SUBJECT` | The id of the subject. A step that changes no state does not set it. |
| `AGENTAPP_FLOW_STATE` | The state of the subject before the step. A step that creates a subject does not set it. |

The way the script ends decides what `flow` records:

| The script | What flow records |
|---|---|
| ends with 0 | The transition. The subject moves to the state `to`. |
| ends with another status | A failed run, with the status in `data.exit_code`. The state stays where it was. |
| does not start | A failed run. The state stays where it was. |

What the script writes to standard output becomes the `text` of the envelope. `flow` keeps the last 20,000 characters of a longer output. Standard error passes through to your terminal.

The version in each ledger record includes a hash of `flow.toml`. When you change the file, the next run leaves a record that says the app changed.

## What flow does not do

- It takes no step by itself. A person or an agent runs each step.
- It does not stop anyone from running a script directly.
- It holds the lock of the ledger while a script runs. Other runs of the same flow wait for a long step.
- It has no timeout and no retry.
- It refuses a run of `flow` from inside the script of a step, with exit status 2.
- The Python implementation has no `flow`.

## Where to go next

- Read [the envelope and the built-in commands](../envelope) for what each run prints.
- Read [the ledger](../ledger) to verify the record of the runs.
- Read [the Rust implementation](../rust) to write an app in Rust when a script is not enough.
