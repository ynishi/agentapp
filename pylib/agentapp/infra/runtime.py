"""Runtime: the ports bundled, and the default way to build them."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import agentapp
from agentapp.app.ports import ActorSource, Clock, LedgerStore, SourceHasher
from agentapp.infra.actor_env import EnvActor
from agentapp.infra.clock import SystemClock
from agentapp.infra.ledger_file import FileLedger
from agentapp.infra.source_hash import DirectoryHasher

STATE_DIR = ".agentapp"
LEDGER_NAME = "ledger.jsonl"


@dataclass(frozen=True)
class Runtime:
    ledger: LedgerStore
    clock: Clock
    hasher: SourceHasher
    actors: ActorSource


def ledger_path(root: Path, app: str) -> Path:
    return root / STATE_DIR / app / LEDGER_NAME


def default_runtime(
    root: Path,
    app: str,
    app_dir: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Runtime:
    """Ledger at ``<root>/.agentapp/<app>/ledger.jsonl``; the version hashes the
    framework package and, when given, the app's package directory ``app_dir``."""
    framework = Path(agentapp.__file__).resolve().parent
    roots = (("framework", framework),)
    if app_dir is not None:
        roots += (("app", app_dir),)
    return Runtime(
        ledger=FileLedger(ledger_path(root, app)),
        clock=SystemClock(),
        hasher=DirectoryHasher(roots),
        actors=EnvActor(environ),
    )
