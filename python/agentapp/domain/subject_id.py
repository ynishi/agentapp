"""Subject ids: the shape ``<prefix>-<n>`` and the next one to hand out.

This is the only place that decides what the next id is.
"""

from __future__ import annotations

import re
from typing import Iterable

from agentapp.domain.machine import Subject


def number_of(prefix: str, subject_id: str) -> int | None:
    """``n`` if ``subject_id`` is exactly ``<prefix>-<n>`` with ``n`` a positive integer.

    ``V-01``, ``V-1a`` and an id of another prefix have no number.
    """
    found = re.fullmatch(rf"{re.escape(prefix)}-([1-9][0-9]*)", subject_id)
    return int(found.group(1)) if found else None


def next_id(subjects: Iterable[Subject], prefix: str) -> str:
    """One past the highest number among the ids of ``prefix``; ``<prefix>-1`` if none.

    Ids of another shape are ignored.
    """
    numbers = [n for s in subjects if (n := number_of(prefix, s.id)) is not None]
    return f"{prefix}-{max(numbers, default=0) + 1}"
