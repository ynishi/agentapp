"""A temporary app with a small machine and a handful of commands, for the run tests."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
from pathlib import Path
from typing import Any

from agentapp.domain.actor import Actor, ActorKind
from agentapp.infra.actor_env import ENV_VAR
from agentapp.infra.runtime import Runtime
from agentapp.management import run_from_argv
from agentapp.testing import MemoryLedger, make_test_runtime
from tests.management.apps import AppTestCase

HUMAN = Actor(ActorKind.HUMAN, "alice")
AI = Actor(ActorKind.AI, "bot")

MACHINE_PY = '''\
from agentapp.domain.actor import ActorKind
from agentapp.domain.machine import Machine, Numbered, Transition

BOTH = frozenset({ActorKind.AI, ActorKind.HUMAN})
HUMAN_ONLY = frozenset({ActorKind.HUMAN})

MACHINE = Machine(
    ("draft", "proposed", "approved"),
    (
        Transition("new", (), "draft", BOTH),
        Transition("propose", ("draft",), "proposed", BOTH),
        Transition("approve", ("proposed",), "approved", HUMAN_ONLY),
    ),
    ids=Numbered("S"),
)
'''

HEADER = (
    "from agentapp.management.base import BaseCommand, CommandError, for_ai\n"
    "from ...calls import CALLS\n"
)


def command(body: str, marker: str = "", arguments: str = "pass") -> str:
    """A command module: ``marker`` is the decorator line, ``body`` the body of handle()."""
    indented = "\n".join("        " + line for line in body.splitlines())
    return (
        f"{HEADER}\n{marker}\nclass Command(BaseCommand):\n"
        f"    help = 'a test command'\n"
        f"    def add_arguments(self, parser):\n        {arguments}\n"
        f"    def handle(self, *args, **options):\n"
        f"        CALLS.append(self.ai.actor.name)\n{indented}\n"
    )


SUBJECT_ARG = "parser.add_argument('plan_id')"

COMMANDS: dict[str, str] = {
    "hello": command("self.stdout.write('hello')"),
    "new": command(
        "return {'plan': options['plan_id']}",
        "@for_ai(transition='new', subject='plan_id')", SUBJECT_ARG,
    ),
    "spawn": command("return {'subject': self.ai.subject}", "@for_ai(transition='new')"),
    "propose": command(
        "return {'plan': options['plan_id']}",
        "@for_ai(transition='propose', subject='plan_id')", SUBJECT_ARG,
    ),
    "approve": command(
        "return {'plan': options['plan_id']}",
        "@for_ai(transition='approve', subject='plan_id')", SUBJECT_ARG,
    ),
    "fail": command("raise CommandError('nope', returncode=3)"),
    "boom": command("raise ValueError('kaput')"),
    "noisy": command("print('printed')\nself.stdout.write('written')"),
    "returns_text": command("return 'from return'"),
    "returns_dict": command("return {'a': 1}"),
    "returns_dict_marked": command("return {'a': 1}", "@for_ai"),
    "returns_int": command("return 5"),
    "returns_empty": command("self.stdout.write('w')\nreturn ''"),
    "echo": command(
        "self.stdout.write(options['word'] + ('!' if options['loud'] else ''))\n"
        "return options['word']",
        "", "parser.add_argument('word')\n        parser.add_argument('--loud', action='store_true')",
    ),
    "peek": command("self.stdout.write('peeked')\nreturn {'seen': True}", "@for_ai(reads=True)"),
    "lookup": command(
        "return 'found ' + options['key']", "@for_ai(reads=True)", "parser.add_argument('key')"
    ),
    "requires": command("return 'got ' + options['must']", "", "parser.add_argument('--must', required=True)"),
}


class Result:
    """One command-line run: the exit code and what went to stdout and stderr."""

    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err

    @property
    def envelope(self) -> dict[str, Any]:
        value = json.loads(self.out)
        assert isinstance(value, dict)
        return value


class RunAppCase(AppTestCase):
    """Each test has an app with ``COMMANDS`` and ``MACHINE_PY``, and an in-memory ledger."""

    def setUp(self) -> None:
        super().setUp()
        (self.root / self.package / "calls.py").write_text("CALLS = []\n")
        (self.root / self.package / "machine.py").write_text(MACHINE_PY)
        for name, source in COMMANDS.items():
            self.add_command(name, source)
        self.ledger = MemoryLedger()
        self.runtime = make_test_runtime(actor=AI, ledger=self.ledger)

    @property
    def calls(self) -> list[str]:
        module = importlib.import_module(f"{self.package}.calls")
        return module.CALLS  # type: ignore[no-any-return]

    def cli(self, *words: str, runtime: Runtime | None = None) -> Result:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_from_argv(
                ["manage.py", *words], app=self.package, runtime=runtime or self.runtime
            )
        return Result(code, out.getvalue(), err.getvalue())

    @property
    def project(self) -> Path:
        """The project root of a launched run: where its file ledger lives."""
        return self.root / "project"

    @property
    def script(self) -> Path:
        """The entry script of a launched run (a file; ``argv[0]``)."""
        return self.root / "manage.py"

    def launched(self, *words: str, actor: Actor = AI, script: bool = True) -> Result:
        """Run as an app's own ``manage.py`` does: no injected runtime, a file ledger.

        With ``script`` false, ``argv[0]`` names no file, as when the command
        line was not started from an entry script.
        """
        self.project.mkdir(exist_ok=True)
        if script:
            self.script.write_text("")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_from_argv(
                [str(self.script), *words], app=self.package, root=self.project,
                environ={ENV_VAR: str(actor)},
            )
        return Result(code, out.getvalue(), err.getvalue())

    def as_human(self) -> Runtime:
        return make_test_runtime(actor=HUMAN, ledger=self.ledger)
