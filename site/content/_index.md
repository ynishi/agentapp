---
title: agentapp
layout: hextra-home
---

{{< hextra/hero-badge link="https://github.com/ynishi/agentapp/blob/main/CONTRIBUTING.md#known-limitations-of-the-prototype" >}}
  Prototype: read the known limitations
{{< /hextra/hero-badge >}}

<div class="hx:mt-6 hx:mb-6">
{{< hextra/hero-headline >}}
  Commands an AI agent uses, and a human signs off.
{{< /hextra/hero-headline >}}
</div>

<div class="hx:mb-12">
{{< hextra/hero-subtitle >}}
  agentapp is a prototype of a command-line framework for AI agents. You write each command in the shape of a Django management command. The framework adds one JSON answer per run, a state machine in which some steps need a person, and a ledger that records every run.
{{< /hextra/hero-subtitle >}}
</div>

<div class="hx:mb-6">
{{< hextra/hero-button text="Get started" link="docs/getting-started/quickstart" >}}
</div>

## What it does

An agent runs the commands of an app. When a step needs a person, such as approving a plan, the agent cannot take it and hands the person the line to run.

{{< hextra/feature-grid >}}
  {{< hextra/feature-card
    title="Django-shaped commands"
    subtitle="A command is a file in `management/commands/` with a `Command` class and a `handle()` method. An agent can write one from what it already knows about Django."
  >}}
  {{< hextra/feature-card
    title="One envelope per run"
    subtitle="Every run prints one JSON object on standard output: its status, its text, its data, the state change and the steps that can follow."
  >}}
  {{< hextra/feature-card
    title="A state machine with a human sign-off"
    subtitle="Each app declares its states and transitions. A transition can be open to an AI or reserved for a person. A refused step exits with status 1."
  >}}
  {{< hextra/feature-card
    title="An append-only ledger"
    subtitle="Every run adds a record to a JSON Lines file. The records form a hash chain, and `audit verify` checks it. Under a file lock, each run reads and appends as one step."
  >}}
  {{< hextra/feature-card
    title="State that is never stored"
    subtitle="The state of a subject, such as a plan, is worked out from the ledger on every run. No file holds a copy that could disagree."
  >}}
  {{< hextra/feature-card
    title="Contract for the agent"
    subtitle="`guide` describes the app. `emit` writes a Claude Code skill, a section for `AGENTS.md`, or a hook, all from the same contract."
  >}}
{{< /hextra/feature-grid >}}

## Why commands have a familiar shape

A coding agent already knows Django's management commands: `class Command(BaseCommand)`, `add_arguments`, `handle`. An app written in that shape needs no new vocabulary. A command with no framework-specific names runs unchanged, and what it writes with `self.stdout` ends up in the `text` of the envelope. The framework adds two names, the `for_ai` decorator and the `self.ai` attribute.

## Why a human signs off

Some steps are a person's decision, such as approving a proposal. The machine marks those transitions as human-only. The framework refuses a run by an AI. The envelope has the status `refused` and carries a line for the person to run. The ledger then shows who took each step.

The actor is a claim the caller makes with the `AGENTAPP_ACTOR` environment variable. The framework does not check it. See [known limitations](docs/limitations).

## Status

agentapp is a prototype. The framework and two sample apps run end to end, but nothing here is stable. It needs Python 3.11 or newer and the standard library only. It has no install step.

## Try it

Run these in a checkout of the repository. The [quickstart](docs/getting-started/quickstart) explains each step.

```sh
plan="python3 -I python/plan/manage.py"
$plan init
$plan new "first plan"
$plan propose P-1
AGENTAPP_ACTOR=human:alice $plan approve P-1 --reason "fine"
$plan status
```
