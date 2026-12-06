---
title: Quickstart
weight: 2
---

This page walks you through the sample app `plan`. You take a plan from `draft` to `done`, see the framework refuse an AI at the step that needs a person, and read what the ledger kept.

A *plan* moves through five states. Only a person may approve or reject a proposal.

```text
(none) -new-> draft -propose-> proposed -approve (human)-> approved -start-> doing -done-> done
                                  └-reject (human)-> draft
```

## Prerequisites

- Meet the [requirements](../requirements).
- Run every command from the root of the repository checkout.

## Walk through the sample app

{{% steps %}}

### Name the app's entry script

```sh
plan="python3 -I python/plan/manage.py"
```

The rest of the steps use `$plan`. Every run prints one JSON object, the envelope, on standard output.

### Create the state

```sh
$plan init
```

`init` makes the app's state directory, `.agentapp/plan/`, with an empty ledger. Run it again and it changes nothing.

### Create and propose a plan

```sh
$plan new "first plan"
$plan propose P-1
```

`new` creates a plan in `draft`. The framework gives it the id `P-1` before the command runs. `propose` moves it to `proposed`.

### Try to approve it as an AI

```sh
$plan approve P-1 --reason "fine"
```

The framework refuses the run, and the command exits with status 1. Without `AGENTAPP_ACTOR`, the actor is an AI, and `approve` needs a person. The envelope has the status `refused`, and its `next` list holds a line to hand to a person.

### Approve it as a person

```sh
AGENTAPP_ACTOR=human:alice $plan approve P-1 --reason "fine"
```

The plan moves to `approved`. The ledger records who did it.

### Finish the plan

```sh
$plan start P-1
$plan done P-1
```

The plan moves to `doing`, then to `done`.

### Read the state and the history

```sh
$plan status
$plan audit why P-1
$plan audit verify
```

`status` lists every plan, its state and the commands allowed now. `audit why P-1` shows who took each step. `audit verify` checks the hash chain of the ledger.

{{% /steps %}}

## Where to go next

- Read the [envelope](../../envelope) that every run prints.
- Run `$plan --help` to list the commands of the app and the built-in ones.
- Run `$plan guide` to read the app's contract: the states, the transitions and who may take each.
- Try the second sample app, `python/viewpoint/`, with `python3 -I python/viewpoint/manage.py`. It keeps review viewpoints. An AI may propose and revise them, and only a person decides which are in force.
- Learn how to [write an app](../../writing-an-app).
