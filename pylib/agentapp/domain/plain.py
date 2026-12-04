"""plain: the one function that turns a wire DTO into JSON values.

It also turns the ledger's storage DTOs (made by ``stored_body`` and ``stored``
in ``domain/record.py``) into the dict a record is written as and its hash is
computed over.

A DTO is a frozen dataclass whose fields are the keys it is written under. A
field written under another key says so in its metadata,
``field(metadata={WIRE: "from"})``; there is no naming convention to guess. A
tag (such as ``kind``) is a field with ``init=False``, so it cannot be passed
to the constructor, and it is written like any other field.
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from typing import Any

# field(metadata={WIRE: "from"}): the key the field is written under.
WIRE = "wire"


def plain(value: Any) -> Any:
    """``value`` as JSON values.

    A dataclass becomes a dict: each field under its metadata key, else under
    its name, ``init=False`` fields included. A tuple or a list becomes a list.
    Of the Mappings, only a ``dict`` is handled: it becomes a new dict with each
    value made plain. Anything else is returned as it is.
    """
    if is_dataclass(value) and not isinstance(value, type):
        return {f.metadata.get(WIRE, f.name): plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return value
