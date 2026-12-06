"""The built-in commands: one module per command in this directory.

They are not discovered like an app's commands (an app may not replace them,
R12); ``builtin_class`` loads one by name. The names are
``agentapp.management.registry.BUILTIN_NAMES``, read from the files here.
"""

from __future__ import annotations

import importlib

from agentapp.domain.machine import Machine
from agentapp.management.registry import (
    BUILTIN_NAMES,
    CommandProblem,
    CommandSpec,
    spec_from_class,
)


def builtin_class(name: str):  # type: ignore[no-untyped-def]
    """The ``Command`` class of the built-in ``name`` (it has ``plan``, see ``builtin.py``)."""
    if name not in BUILTIN_NAMES:
        raise KeyError(name)
    return importlib.import_module(f"{__name__}.{name}").Command


def builtin_specs() -> dict[str, CommandSpec]:
    """The CommandSpec of every built-in, by name, in name order.

    A built-in is never tied to a transition, so there is no machine to resolve
    against, and none of them can be a problem.
    """
    specs: dict[str, CommandSpec] = {}
    for name in sorted(BUILTIN_NAMES):
        match spec_from_class(name, builtin_class(name), Machine((), ())):
            case CommandSpec() as spec:
                specs[name] = spec
            case CommandProblem() as problem:
                raise ValueError(f"built-in command '{name}': {problem.what}: {problem.why}")
    return specs
