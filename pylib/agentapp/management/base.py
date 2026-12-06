"""What a command module imports: ``BaseCommand``, ``CommandError`` and friends.

The shape follows the documented behaviour of management commands: a
``Command`` class with ``help``, ``add_arguments`` and ``handle``. Everything
this framework adds is reached through two names: the ``for_ai`` decorator and
the ``self.ai`` attribute.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType
from typing import (
    Any,
    Callable,
    Mapping,
    NoReturn,
    Sequence,
    TextIO,
    TypeVar,
    assert_never,
    overload,
)

from agentapp.domain.actor import Actor
from agentapp.domain.machine import AtSubject, NoSubject, Subject, project
from agentapp.domain.record import Record

# Options of the documented form that this framework does not define. The
# execution path recognises them and answers "not supported". This tuple is the
# only list of them; the flag spellings below are derived from it.
UNSUPPORTED_OPTIONS: tuple[str, ...] = ("settings", "pythonpath", "skip_checks")


def unsupported_flag(name: str) -> str:
    """The command-line flag of an option name: ``skip_checks`` -> ``--skip-checks``."""
    return "--" + name.replace("_", "-")


# Derived, never written by hand. A command-line token is refused when the part
# before any ``=`` equals one of these exactly, so a positional value that
# happens to read ``settings`` is not refused.
UNSUPPORTED_FLAGS: frozenset[str] = frozenset(unsupported_flag(n) for n in UNSUPPORTED_OPTIONS)


def unsupported_error(shown: str) -> CommandError:
    """The error for an unsupported option; ``shown`` is what the caller wrote.

    It is a flag on the command line (``--settings``) and a keyword name from
    code (``settings``). This is the only place that words the message.
    """
    return CommandError(f"Error: {shown} is not supported by this framework")


def refuse_unsupported_flags(tokens: Sequence[Any]) -> None:
    """Raise ``unsupported_error`` for the first token that is an unsupported flag.

    The command line and ``call_command``'s positional arguments both go through
    here, so the same input is refused the same way. What follows ``--`` is
    positional, as argparse reads it, and is never refused.
    """
    for token in (str(t) for t in tokens):
        if token == "--":
            break
        flag = token.split("=")[0]
        if flag in UNSUPPORTED_FLAGS:
            raise unsupported_error(flag)

# Options every command accepts, by dest. ``--no-color`` does nothing.
DEFAULT_OPTION_DESTS: tuple[str, ...] = (
    "help", "version", "verbosity", "traceback", "no_color",
)

VERSION = "0"


class CommandError(Exception):
    """A command failed in a way its author expected; ``returncode`` is its exit code."""

    def __init__(self, *args: object, returncode: int = 1) -> None:
        super().__init__(*args)
        self.returncode = returncode


class Refused(CommandError):
    """Raised by ``call_command`` when a transition is refused."""


class CommandParser(argparse.ArgumentParser):
    """An argument parser whose errors depend on where the command came from.

    From the command line it behaves like ``argparse`` (message, exit 2).
    Called from code it raises ``CommandError("Error: <message>")``.
    """

    def __init__(
        self,
        *,
        missing_args_message: str | None = None,
        called_from_command_line: bool = False,
        **kwargs: Any,
    ) -> None:
        self.missing_args_message = missing_args_message
        self.called_from_command_line = called_from_command_line
        super().__init__(**kwargs)

    def parse_args(  # type: ignore[override]
        self, args: Sequence[str] | None = None, namespace: Any = None
    ) -> Any:
        if self.missing_args_message and not (args or ()):
            self.error(self.missing_args_message)
        return super().parse_args(args, namespace)

    def error(self, message: str) -> NoReturn:
        if self.called_from_command_line:
            super().error(message)
        raise CommandError(f"Error: {message}")


class OutputWrapper:
    """A writable that adds an ending to each message and keeps what it was given.

    ``getvalue()`` returns everything written; the execution path puts it in the
    envelope's ``text``. When ``out`` is given, writes are passed on to it too.
    """

    def __init__(self, out: TextIO | None = None, ending: str = "\n") -> None:
        self._out = out
        self.ending = ending
        self._parts: list[str] = []

    def write(
        self,
        msg: str = "",
        style_func: Callable[[str], str] | None = None,
        ending: str | None = None,
    ) -> None:
        ending = self.ending if ending is None else ending
        if ending and not msg.endswith(ending):
            msg += ending
        if style_func is not None:
            msg = style_func(msg)
        self._parts.append(msg)
        if self._out is not None:
            self._out.write(msg)

    def flush(self) -> None:
        if self._out is not None:
            self._out.flush()

    def getvalue(self) -> str:
        return "".join(self._parts)


@dataclass(frozen=True)
class AiContext:
    """What a running command may read: who runs it, the subject, the state, the records.

    ``subject`` is the id of the subject the run acts on: the id the caller
    gave, or the id the framework gave a new subject before the command ran
    (reading it without a subject is an error). ``state`` is that subject's
    state before the command ran (``None`` when it has none yet); ``records``
    is the ledger so far; ``subjects`` is the same ledger folded into the
    subjects that exist, by id, each with its state and the steps that led to it
    (``Subject.last_kept`` is the latest value of every field a step kept). A
    command that reports on subjects reads ``subjects``, not ``records``. All
    are read-only.
    """

    actor: Actor
    at: AtSubject | NoSubject
    records: tuple[Record, ...]

    @property
    def state(self) -> str | None:
        match self.at:
            case AtSubject(state=state):
                return state
            case NoSubject():
                return None
            case unknown:
                assert_never(unknown)

    @property
    def subject(self) -> str:
        match self.at:
            case AtSubject(subject=subject):
                return subject
            case NoSubject():
                raise RuntimeError("self.ai.subject is available only to a command tied to a transition")
            case unknown:
                assert_never(unknown)

    @cached_property
    def subjects(self) -> Mapping[str, Subject]:
        return MappingProxyType({s.id: s for s in project(self.records)})


@dataclass(frozen=True)
class Unmarked:
    """A command without ``for_ai``: no transition, and it returns a str or ``None``."""


@dataclass(frozen=True)
class Marked:
    """``@for_ai`` with no transition: the command may return a dict."""


@dataclass(frozen=True)
class Reads:
    """``@for_ai(reads=True)``: a command with no transition that says it only reads.

    Like ``Marked``, it may return a dict. The word is a promise by the
    command's author: the framework does not check that the command writes
    nothing but the ledger line every run leaves. ``emit`` uses it to decide
    which commands a hook may run for the agent.
    """


@dataclass(frozen=True)
class SubjectArg:
    """The argument that holds the subject's id."""

    dest: str


@dataclass(frozen=True)
class NoSubjectArg:
    """The command names no subject argument (a creating command's new id is given by the framework)."""


@dataclass(frozen=True)
class Tied:
    """``@for_ai(transition=...)``: the command takes a transition of the app's machine.

    ``transition`` is a name; discovery looks it up in the app's machine and
    resolves it (``TiedTo`` or ``TiedToMissing`` in ``registry``). Which
    arguments the transition's record keeps is declared on the machine's
    ``Transition``, not here.
    """

    transition: str
    subject: SubjectArg | NoSubjectArg = NoSubjectArg()


# What ``for_ai`` records on a command class.
AiMarker = Marked | Reads | Tied
# What a command class is, as ``marker_of`` reads it, before discovery resolves a ``Tied``.
Marker = Unmarked | Marked | Reads | Tied


_MARKER_ATTR = "__for_ai__"
C = TypeVar("C", bound=type)


@overload
def for_ai(cls: C) -> C: ...
@overload
def for_ai(
    *, transition: str | None = None, subject: str | None = None, reads: bool = False
) -> Callable[[C], C]: ...
def for_ai(
    cls: Any = None,
    *,
    transition: str | None = None,
    subject: str | None = None,
    reads: bool = False,
) -> Any:
    """Mark a command class. ``@for_ai`` or ``@for_ai(transition=..., subject=...)``
    or ``@for_ai(reads=True)``.

    A marked command may return a dict from ``handle`` and may be tied to a
    transition. ``reads=True`` says the command only reads, so it takes no
    transition: giving both is a ``TypeError``. The mark sits on the class, not
    on its instances.

    The keywords are checked here, once, and turned into a ``Marked``, a
    ``Reads`` or a ``Tied``; nothing after this point sees them as separate
    options.
    """
    marker = _marker(transition, subject, reads)

    def mark(target: C) -> C:
        if not isinstance(target, type):
            raise TypeError("for_ai marks a command class, not a function or instance")
        setattr(target, _MARKER_ATTR, marker)
        return target

    return mark if cls is None else mark(cls)


def _marker(transition: str | None, subject: str | None, reads: bool) -> AiMarker:
    if reads and transition is not None:
        raise TypeError("for_ai: reads=True means the command only reads, so it takes no transition")
    if subject is not None and transition is None:
        raise ValueError("for_ai: subject needs a transition")
    if reads:
        return Reads()
    if transition is None:
        return Marked()
    named = NoSubjectArg() if subject is None else SubjectArg(subject)
    return Tied(transition, named)


def marker_of(command: Any) -> Marker:
    """What a command class or instance is: ``Unmarked()`` when it has no ``for_ai`` mark."""
    found = getattr(command, _MARKER_ATTR, None)
    return found if isinstance(found, (Marked, Reads, Tied)) else Unmarked()


class BaseCommand:
    """Base of every command. Only ``handle`` must be written."""

    help: str = ""

    def __init__(self, stdout: TextIO | None = None, stderr: TextIO | None = None) -> None:
        self.stdout = OutputWrapper(stdout)
        self.stderr = OutputWrapper(stderr)
        self._ai: AiContext | None = None

    @property
    def ai(self) -> AiContext:
        """Actor, subject, state and records of the running command (read-only)."""
        if self._ai is None:
            raise RuntimeError("self.ai is available only while a command runs")
        return self._ai

    def attach_ai(self, context: AiContext) -> None:
        """Used by the execution path to give the command its ``self.ai``."""
        self._ai = context

    def get_version(self) -> str:
        return VERSION

    def create_parser(
        self, prog_name: str, subcommand: str, called_from_command_line: bool = False
    ) -> CommandParser:
        parser = CommandParser(
            prog=f"{prog_name} {subcommand}",
            description=self.help or None,
            called_from_command_line=called_from_command_line,
        )
        parser.add_argument("--version", action="version", version=self.get_version())
        parser.add_argument(
            "-v", "--verbosity", default=1, type=int, choices=[0, 1, 2, 3],
            help="Verbosity level; 0=minimal output, 1=normal output, 2=verbose, 3=very verbose",
        )
        parser.add_argument(
            "--traceback", action="store_true", help="Show the traceback of a failure."
        )
        parser.add_argument("--no-color", action="store_true", help="Accepted; does nothing.")
        self.add_arguments(parser)
        return parser

    def add_arguments(self, parser: CommandParser) -> None:
        """Add the command's own arguments to ``parser``."""

    def handle(self, *args: Any, **options: Any) -> Any:
        raise NotImplementedError("a command must define handle()")


def option_names(parser: argparse.ArgumentParser) -> dict[str, str]:
    """Map each keyword name for an option to its dest.

    The name is the shortest option string without its leading dashes and with
    ``-`` turned into ``_`` (so ``--dry-run`` is ``dry_run``).
    """
    return {
        min(a.option_strings).lstrip("-").replace("-", "_"): a.dest
        for a in parser._actions
        if a.option_strings
    }


def _required_tokens(action: argparse.Action, value: Any) -> list[str]:
    flag = min(action.option_strings)
    if action.nargs == 0:
        return [flag] if value else []
    values = value if isinstance(value, (list, tuple)) else [value]
    if isinstance(action, argparse._AppendAction):
        return [t for v in values for t in (flag, str(v))]
    return [flag, *(str(v) for v in values)]


def _resolve_option_names(
    parser: argparse.ArgumentParser, options: Mapping[str, Any]
) -> dict[str, Any]:
    names = option_names(parser)
    dests = {a.dest for a in parser._actions}
    unknown = sorted(k for k in options if k not in names and k not in dests)
    if unknown:
        valid = sorted(dests | set(names))
        raise TypeError(
            f"Unknown option(s) for command: {', '.join(unknown)}. "
            f"Valid options are: {', '.join(valid)}."
        )
    return {names.get(k, k): v for k, v in options.items()}


@dataclass(frozen=True)
class Parsed:
    """One command's arguments, as ``handle`` gets them and as the parser read them.

    ``options`` is what ``handle`` receives. ``values`` is the parser's own
    output. On the command line the two are the same. From code they differ:
    Django hands ``handle`` the keyword values as given, while what a transition
    keeps in the ledger must be the parsed value, so that a kept field has one
    type however the command was called.
    """

    options: dict[str, Any]
    values: dict[str, Any]

    @classmethod
    def same(cls, parsed: dict[str, Any]) -> Parsed:
        return cls(parsed, parsed)


def parse_call_arguments(
    parser: CommandParser, args: Sequence[Any], options: Mapping[str, Any]
) -> dict[str, Any]:
    """Resolve ``call_command(name, *args, **options)`` into the options for ``handle``."""
    return parse_call(parser, args, options).options


def parse_call(
    parser: CommandParser, args: Sequence[Any], options: Mapping[str, Any]
) -> Parsed:
    """Resolve ``call_command(name, *args, **options)`` into ``Parsed``.

    A keyword is a dest or the dash-less form of an option string. A required
    option given by keyword, or one in a required mutually exclusive group, goes
    through the parser, so the parser's own checks apply. An unknown keyword
    raises ``TypeError``; a parser error raises ``CommandError("Error: ...")``.
    """
    given = _resolve_option_names(parser, options)
    tokens = [str(a) for a in args]
    in_required_group = {
        id(action)
        for group in parser._mutually_exclusive_groups if group.required
        for action in group._group_actions
    }
    for action in parser._actions:
        must_parse = action.required or id(action) in in_required_group
        if action.option_strings and must_parse and action.dest in given:
            tokens += _required_tokens(action, given[action.dest])
    values = vars(parser.parse_args(tokens))
    return Parsed({**values, **given}, values)
