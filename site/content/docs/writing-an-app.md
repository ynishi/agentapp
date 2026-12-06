---
title: Writing an app
weight: 4
---

This page shows how to lay out an app and what a command can use. The sample app `python/plan/` is the model; read it next to this page.

An *app* is a Python package with one entry script. It has a *machine*, which declares the states and the transitions between them, and *commands*, each a file that can take a transition.

## Lay out the package

```text
plan/
  manage.py                    the entry script
  machine.py                   the machine: MACHINE
  management/commands/new.py   one file per command
```

The entry script calls `execute_from_command_line(sys.argv, app="plan")`. Each run has one app: the one whose script ran. The app's machine is the value `MACHINE` in `machine.py`. An app without a machine has no transitions.

## Declare the machine

A machine lists its states and its transitions. A *transition* has a name, the states it starts from, the state it ends in, and the kinds of actor that may take it. A transition with no start state creates a *subject*, such as a plan.

```python
from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Numbered, Transition

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN_ONLY = frozenset({ActorKind.HUMAN})

MACHINE = Machine(
    ("draft", "proposed", "approved"),
    (
        Transition("new", (), "draft", BOTH, keeps=("title",)),
        Transition("propose", ("draft",), "proposed", BOTH),
        Transition("approve", ("proposed",), "approved", HUMAN_ONLY),
    ),
    ids=Numbered("P"),
)
```

Three parts need a word of explanation:

- `HUMAN_ONLY` reserves a transition for a person. The framework refuses an AI that tries it.
- `keeps` names the values the transition writes into its ledger record. Each name is the dest of a required argument of every command tied to the transition. The record keeps the parsed value, so a later reader sees the input the caller gave.
- `ids` says how a new subject gets its id. `Numbered("P")` gives `P-1`, `P-2` and so on. `GivenIds()` gives none: the caller always names the new subject.

## Write a command

A command is a file in `management/commands/` with a `Command` class. The name of the file is the name of the command. The class has `help`, `add_arguments` and `handle`, as in Django.

```python
from dataclasses import asdict

from agentapp.management.base import BaseCommand, for_ai
from plan import machine
from plan.wire import Created


@for_ai(transition=machine.NEW)
class Command(BaseCommand):
    help = "Create a plan in draft."

    def add_arguments(self, parser):
        parser.add_argument(machine.TITLE)

    def handle(self, *args, **options):
        return asdict(Created(self.ai.subject, options[machine.TITLE]))
```

Import from `agentapp.management.base`, not from `django`. A command with no framework-specific names runs unchanged. What it writes with `self.stdout` or `print` ends up in the `text` of the envelope, also when the run fails.

## Tie a command to a transition

`for_ai` marks a command class. It has three forms:

| Form | What it means |
|---|---|
| no `for_ai` | The command returns a string or `None`, and takes no transition. |
| `@for_ai` | The command may return a dict. It takes no transition. |
| `@for_ai(transition="name", subject="dest")` | The command takes the transition `name`. `subject` is the dest of the argument that holds the subject's id. |

A command that creates a subject needs no `subject` argument when the machine has `ids=Numbered(...)`: the framework decides the id before `handle()` runs. When the machine has `GivenIds()`, the command takes an argument for the id and names it in `subject`.

## Read the context with self.ai

While a command runs, `self.ai` holds the values below. A command can only read them.

| Name | Meaning |
|---|---|
| `self.ai.actor` | Who runs the command. |
| `self.ai.subject` | The id of the subject the run acts on: the one the caller gave, or the one the framework gave a new subject. Reading it in a command with no transition is an error. |
| `self.ai.state` | The subject's state before the command ran, or `None`. |
| `self.ai.records` | The ledger so far. |
| `self.ai.subjects` | The ledger folded into the subjects that exist, by id. Each has its state and the steps that led to it. |

A command that reports on many subjects, such as `list` in the viewpoint app, reads `self.ai.subjects`.

## Check the commands

At startup, the framework checks each command against the machine. A command that names an unknown transition, or keeps an argument it cannot, shows in the help as unusable, with the reason.
