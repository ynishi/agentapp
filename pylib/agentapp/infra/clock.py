"""Clock adapter: the current UTC time as ISO-8601."""

from __future__ import annotations

from datetime import datetime, timezone


class SystemClock:
    def now(self) -> str:
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return stamp.replace("+00:00", "Z")
