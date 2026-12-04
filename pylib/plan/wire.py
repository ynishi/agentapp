"""The data shapes the plan app's transition commands return.

Each command turns one of these into a dict with ``dataclasses.asdict``. They
live here, outside ``management/commands/``, so that each shape is defined once
and no module there is mistaken for a command.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PlanRef:
    plan: str


@dataclass(frozen=True)
class Decision:
    plan: str
    reason: str


@dataclass(frozen=True)
class Created:
    # The framework reads the new subject's id from this key.
    subject: str
    title: str
