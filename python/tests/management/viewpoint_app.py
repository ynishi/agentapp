"""The viewpoint sample app as an ``AppContract``, for the tests of contract, emit and the hook.

The commands are discovered once and shared: the contract is built from plain
values, so no test changes them.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Mapping

import viewpoint
from agentapp.management.commands import builtin_specs
from agentapp.management.contract import AppContract, Launch, Launched, app_contract
from agentapp.management.registry import CommandSpec, discover
from viewpoint.machine import MACHINE

SUMMARY = (viewpoint.__doc__ or "").strip().splitlines()[0]
LAUNCH = Launch(Path("/work/vp/manage.py"), Path("/work/vp"))
HUMAN_ONLY_TRANSITIONS = ("adopt", "reject", "decline", "retire")
OPEN_TRANSITIONS = ("propose", "revise")
READ_COMMANDS = ("checklist", "list", "search", "show", "stats")


@functools.cache
def specs() -> Mapping[str, CommandSpec]:
    commands_dir = Path(next(iter(viewpoint.__path__))) / "management" / "commands"
    found = discover("viewpoint", commands_dir, MACHINE)
    assert not found.problems, found.problems
    return found.specs


@functools.cache
def builtins() -> Mapping[str, CommandSpec]:
    """The built-in commands, discovered once."""
    return builtin_specs()


def contract(launch: Launched = LAUNCH) -> AppContract:
    return app_contract("viewpoint", SUMMARY, MACHINE, specs(), builtins(), launch)
