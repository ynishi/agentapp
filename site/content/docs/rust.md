---
title: The Rust implementation
weight: 6
---

This page shows how to build and run the Rust implementation of agentapp, write a new app with it, and see how a Rust command differs from a Python one.

## What the Rust implementation is

The repository has two implementations of the same framework. The Python one is in `python/`. The Rust one is in `rust/`.

- Both print the same [envelope](../envelope) and write the same [ledger](../ledger) lines. Both read the same golden files in `conformance/golden/`, and their tests check the output byte for byte.
- The Rust implementation is a prototype. Its crate has `publish = false` and is absent from crates.io. You vendor it: you copy it into your project, or you depend on it by path.
- It has the built-in commands, the two sample apps `plan` and `viewpoint`, and a scaffold that writes a new app.
- It has `flow`, which runs the scripts a project already has behind a state machine. See [run your scripts with flow](../flow).

Read the [known limitations](../limitations) first. They apply to both implementations.

## What you need

- A Rust toolchain that supports edition 2024, with `cargo`.
- A checkout of the [agentapp repository](https://github.com/ynishi/agentapp).

Unlike the Python implementation, the Rust one depends on crates. `cargo` downloads them on the first build.

## Build the programs

Run this from the root of the checkout:

```sh
cargo build --release --manifest-path rust/Cargo.toml
```

It builds four programs into `rust/target/release/`:

| Program | Its job |
|---|---|
| `plan` | The sample app `plan`. |
| `viewpoint` | The sample app `viewpoint`. |
| `agentapp` | The scaffold, which writes a new app or adds a command to one. |
| `flow` | Runs the scripts a project already has behind a state machine. See [run your scripts with flow](../flow). |

A Rust app is a program, so there is no entry script. Like the Python apps, you run it from the project root. It keeps its state in the state directory `.agentapp` of the current directory.

The Python and Rust sample apps keep their state in the same place, the directory `plan` under `.agentapp`. Run one of them in a project root, or start from a root that has no `.agentapp` directory.

## Walk through the sample app

This is the walk of the [quickstart](../getting-started/quickstart), with the Rust program. A plan goes through `draft`, `proposed` and `approved`. Only a person may approve it.

{{% steps %}}

### Name the program

```sh
plan=rust/target/release/plan
```

The rest of the steps use `$plan`. Every run prints one JSON object, the envelope, on standard output.

### Create the state

```sh
$plan init
```

`init` makes the state directory `plan` under `.agentapp`, with an empty ledger.

### Create and propose a plan

```sh
$plan new "first plan"
$plan propose P-1
```

`new` creates the plan `P-1` in `draft`. `propose` moves it to `proposed`.

### Approve it as a person

```sh
AGENTAPP_ACTOR=human:alice $plan approve P-1 --reason "fine"
```

The plan moves to `approved`. Without `AGENTAPP_ACTOR`, the actor is an AI, and the framework refuses `approve` with exit status 1.

### Read the state

```sh
$plan status
```

`status` lists every plan, its state and the commands allowed now. `audit why P-1` and `audit verify` work as in the quickstart.

{{% /steps %}}

## Write a new app

The `agentapp` program writes an app for you. An app is a crate of its own that depends on the framework by path.

{{% steps %}}

### Write the app

```sh
rust/target/release/agentapp new todo --dir apps
```

This writes the crate `apps/todo`. Use `--dir` to say where it goes (the default is the current directory). Use `--framework PATH` to say which agentapp crate it depends on (the default is the crate that holds the program's source). The command refuses to overwrite a file.

The program prints one JSON object. It holds the status, the files it wrote, and the next step.

### Declare the machine

Open `apps/todo/src/models/machine.rs`. It declares two states and two transitions: `new`, which an AI or a person may take, and `finish`, which needs a person. Change them to fit your app. [Writing an app](../writing-an-app) explains states, transitions, and `keeps`. To say who approves a step beyond the kind of actor, see [who approves a step](#who-approves-a-step).

### Add a command

```sh
rust/target/release/agentapp add finish --moves Finish --dir apps/todo
```

This writes `src/application/finish.rs` and puts its `mod` line and its entry in `src/application/mod.rs`. Each command takes one of three forms:

| Flag | The command |
|---|---|
| `--creates T` | creates a subject with the transition `T`. |
| `--moves T` | moves a subject with the transition `T`. |
| `--reads` | takes no transition and only reads. |

`T` is the name of a variant in `machine.rs`, such as `Finish`. The file holds a stub with `TODO` lines. Write what the command does in `execute`.

### Build and run it

```sh
cargo build --manifest-path apps/todo/Cargo.toml
apps/todo/target/debug/todo init
apps/todo/target/debug/todo new "write the page"
```

Run the program from the project root, like any other app. It keeps its state in the directory `todo` under `.agentapp`.

{{% /steps %}}

## Who approves a step

By default, `by [...]` decides who may take a transition: an AI, a person, or both. In the Rust implementation a transition can also name its approver. Add an `approver` clause after `by [...]`:

```rust
agentapp::machine! {
    states { Draft = "draft", Proposed = "proposed", Approved = "approved", Signed = "signed" }
    ids: Numbered("N");
    transitions {
        New = "new": [] -> Draft, by [Ai, Human], keeps ["title"];
        Propose = "propose": [Draft] -> Proposed, by [Ai, Human];
        Approve = "approve": [Proposed] -> Approved, by [Ai, Human], approver OtherThan(Propose);
        Sign = "sign": [Approved] -> Signed, by [Ai], approver Named("ai:reviewer");
    }
}
```

| Approver | Who may take the step |
|---|---|
| none | Any actor of a kind in `by [...]`. This is the default. |
| `Named("ai:reviewer")` | Only that actor. Its kind must be in `by [...]`. |
| `OtherThan(Propose)` | Any actor of an allowed kind except the one who last took `Propose` on the subject. |

`OtherThan` reads the ledger to find who took the named step. If nobody took it yet, the approver excludes nobody. If the record does not say who took it, the framework refuses the step for everyone. The program checks the declaration when it starts: a `Named` value must be an actor such as `ai:reviewer`, and `OtherThan` must name a transition of the same machine.

When the approver refuses a run, the envelope says who to hand the step to. With the preceding machine:

- After `ai:bot` runs `propose N-1`, the next step `approve N-1` has `allowed: false` and `needs: "another actor"`. Its `hand_off` line leaves the actor for you to fill in, as `AGENTAPP_ACTOR="<actor other than ai:bot>"`.
- If `ai:bot` runs `approve N-1` anyway, the framework refuses the run with exit status 1. The error says `'approve' needs an actor other than ai:bot, who took 'propose'`.
- After the approval, the next step `sign N-1` has `needs: "named actor"`, and its `hand_off` line runs the command as `AGENTAPP_ACTOR=ai:reviewer`.

With this, you can have one agent propose and a review agent approve, and keep a person for the steps that need one. The actor is still a claim, so `OtherThan` makes sure the two claims differ, not who ran the command. See the [known limitations](../limitations). The Python implementation has no `approver` yet.

## The layout of a Rust app

`agentapp new` writes the files below. The layout keeps the rules of the app apart from everything that touches the outside.

```text
todo/
  Cargo.toml                    the crate, with the framework as a path dependency
  src/
    main.rs                     the entry: loads the config and calls the framework
    config.rs                   reads the environment and the current directory
    models/machine.rs           the machine: states, transitions, ids
    application/mod.rs          the list of commands, `app()`
    application/new.rs          one file per command
    port.rs                     traits for what a command needs from outside
    adapter/mod.rs              the implementations of those traits
```

- `models` holds what the app is: its machine, and the values of its subjects. The code here uses no file, environment, or clock.
- `application` holds the commands, one per file. A command asks `port` for what it needs from outside.
- `port` holds the traits the commands need, such as a file or a clock. You write a trait on the side that uses it.
- `adapter` holds the implementations of those traits. This code may use a file, a service, or the environment.
- `config` is the only place that reads the environment, the current directory and the path of the program.
- `main` loads the config once and hands the app and the settings to the framework's entry. It holds no rule and no command.

The sample app `rust/src/apps/plan/` has the same layout.

## How the commands of the two implementations differ

A Python command is a Django-shaped class: a file in `management/commands/` with a `Command` class and a `handle()` method. A Rust command is a type that implements the framework's `Command` trait, from `agentapp::adapter::cli`. The trait has five parts:

| Part | What it gives |
|---|---|
| `name` | The name of the command. |
| `help` | What the command does, in one sentence. |
| `role` | How the command relates to the machine (see below). |
| `args` | The arguments, declared with `clap`. |
| `execute` | What the command does. It gets the parsed arguments, the actor, the subject it acts on and the ledger's records. |

`role` replaces the `for_ai` decorator of Python. It has four values:

- `Role::Creates(rule)`: the command creates a subject with a transition.
- `Role::Moves { rule, subject_arg }`: the command moves a subject. `subject_arg` is the id of the argument that holds the subject's id.
- `Role::Reads`: the command takes no transition and says it only reads.
- `Role::Plain`: the command takes no transition.

`execute` returns a value instead of printing. The helpers in `agentapp::kit` read an argument, give the subject's id and build the data of the envelope.

The ideas are the ones of the Python page: a machine, transitions, a subject, an actor. Read [writing an app](../writing-an-app) for them. Where Python has `self.ai.subject`, a Rust command gets the subject as an argument of `execute`.

## Where to go next

- Read the [roadmap](../roadmap) for the next steps of the Rust implementation.
- Read `rust/src/apps/plan/` next to this page. The sample app has the layout this page describes.
