"""JSONL ledger with ``fcntl.flock``: one record per line, one write, fsync."""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from agentapp.app.ports import LedgerBroken, LedgerHandle, LedgerMissing
from agentapp.domain.record import Record


def parse_ledger(data: bytes) -> list[Record]:
    """Parse the file's bytes; any bad line raises ``LedgerBroken`` with its number."""
    if not data:
        return []
    lines = data.split(b"\n")
    if lines[-1] == b"":
        lines.pop()  # the newline that ends the last line
    return [_parse_line(number, raw) for number, raw in enumerate(lines, 1)]


def _parse_line(number: int, raw: bytes) -> Record:
    try:
        decoded = json.loads(raw.decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("not a JSON object")
        return Record.from_dict(decoded)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise LedgerBroken(number, f"{type(error).__name__}: {error}") from error


def encode_record(record: Record) -> bytes:
    text = json.dumps(
        record.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return (text + "\n").encode("utf-8")


class _FileHandle:
    def __init__(self, fd: int) -> None:
        self._fd = fd

    def _read_all(self) -> bytes:
        size = os.fstat(self._fd).st_size
        return os.pread(self._fd, size, 0) if size else b""

    def records(self) -> list[Record]:
        return parse_ledger(self._read_all())

    def append(self, record: Record) -> None:
        size = os.fstat(self._fd).st_size
        if size and os.pread(self._fd, 1, size - 1) != b"\n":
            count = self._read_all().count(b"\n") + 1
            raise LedgerBroken(count, "last line is not terminated")
        payload = encode_record(record)
        written = os.write(self._fd, payload)  # O_APPEND: one write call
        if written != len(payload):
            raise OSError(f"short write to ledger: {written} of {len(payload)}")
        os.fsync(self._fd)


class FileLedger:
    """LedgerStore over ``<dir>/ledger.jsonl``; the lock is on that file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def exists(self) -> bool:
        return self.path.parent.is_dir()

    def create(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()

    @contextmanager
    def transact(self) -> Iterator[LedgerHandle]:
        if not self.exists():
            raise LedgerMissing(str(self.path.parent))
        fd = os.open(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield _FileHandle(fd)
        finally:
            os.close(fd)  # closing releases the lock
