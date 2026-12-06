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
    """Parse the file's bytes; any bad line raises ``LedgerBroken`` with its number.

    Every record is written with its newline in one write, so a last line
    without one was cut short, even when what is left happens to parse.
    """
    if not data:
        return []
    lines = data.split(b"\n")
    if lines[-1] != b"":
        raise LedgerBroken(len(lines), "last line is not terminated (cut short)")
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
    """LedgerStore over ``<dir>/ledger.jsonl``; the lock is on that file.

    Only ``create`` makes the file. A run that finds it gone is told to run
    ``init`` rather than silently starting a new chain, which would hide that
    the history was lost.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def exists(self) -> bool:
        return self.path.is_file()

    def create(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()

    @contextmanager
    def transact(self) -> Iterator[LedgerHandle]:
        try:
            fd = os.open(self.path, os.O_RDWR | os.O_APPEND)
        except FileNotFoundError:
            raise LedgerMissing(str(self.path)) from None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield _FileHandle(fd)
        finally:
            os.close(fd)  # closing releases the lock
