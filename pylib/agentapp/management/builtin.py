"""What a built-in command module provides, and what it is given.

A built-in (``management/commands/<name>.py`` of this package) is written like
an app command: ``class Command(BaseCommand)`` with ``help`` and
``add_arguments``, so its arguments are read by the same parser and described by
the same ``CommandSpec``. Instead of ``handle`` it defines ``plan``, which turns
the parsed arguments into a ``Plan``: the executor that ``run`` calls under the
ledger lock, and how the run uses the ledger. A built-in is never tied to a
transition, so it never changes a subject's state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping

from agentapp.app.run import Executor, LedgerUse
from agentapp.domain.machine import Machine
from agentapp.management.contract import Launched
from agentapp.management.registry import CommandSpec


@dataclass(frozen=True)
class BuiltinContext:
    """What a built-in may look at: the app's machine and commands, where it was
    started, and the app version."""

    machine: Machine
    specs: Mapping[str, CommandSpec]  # the app's commands, not the built-ins
    builtin_specs: Mapping[str, CommandSpec]  # the built-in commands, by name
    launch: Launched  # NoLaunch when where the app was started is not known
    app_version: Callable[[], str]
    package: str
    summary: str  # the first line of the app package's docstring; the package name if none


@dataclass(frozen=True)
class Plan:
    execute: Executor
    ledger: LedgerUse = LedgerUse.SOUND  # how the run uses the ledger (see ``LedgerUse``)
