"""Temporary app packages for tests: one directory, importable, removed after."""

from __future__ import annotations

import itertools
import sys
import tempfile
import unittest
from pathlib import Path

_counter = itertools.count(1)

HELLO = '''\
from agentapp.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Say hello."

    def add_arguments(self, parser):
        parser.add_argument("who", nargs="?", default="world")
        parser.add_argument("--shout", action="store_true")

    def handle(self, *args, **options):
        who = options["who"].upper() if options["shout"] else options["who"]
        self.stdout.write("hello " + who)
        return None
'''


class AppTestCase(unittest.TestCase):
    """Gives each test a fresh app package on ``sys.path``."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        sys.path.insert(0, str(self.root))
        self.addCleanup(self._forget)
        self.package = f"tmpapp{next(_counter)}"
        self.commands_dir = self.root / self.package / "management" / "commands"
        self.commands_dir.mkdir(parents=True)
        for directory in (
            self.root / self.package,
            self.root / self.package / "management",
            self.commands_dir,
        ):
            (directory / "__init__.py").write_text("")

    def _forget(self) -> None:
        sys.path.remove(str(self.root))
        for name in [m for m in sys.modules if m.split(".")[0] == self.package]:
            del sys.modules[name]

    def add_command(self, name: str, source: str) -> None:
        (self.commands_dir / f"{name}.py").write_text(source)
