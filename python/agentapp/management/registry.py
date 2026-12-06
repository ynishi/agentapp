"""Finding the commands of an app, loading them, and describing them (CommandSpec).

Discovery never raises for a bad command module: what is wrong is reported as a
``CommandProblem`` in the ``Discovery`` result, so the caller can answer with an
``unusable`` outcome (R12) instead of crashing.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import pkgutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, assert_never

from agentapp.domain.machine import GivenIds, Machine, Numbered, Transition
from agentapp.management.base import (
    DEFAULT_OPTION_DESTS,
    BaseCommand,
    Marked,
    NoSubjectArg,
    Reads,
    SubjectArg,
    Tied,
    Unmarked,
    marker_of,
)

BASE_IMPORT = "agentapp.management.base"


@dataclass(frozen=True)
class ArgumentSpec:
    dest: str
    flags: tuple[str, ...]  # empty for a positional argument
    required: bool
    help: str
    takes_value: bool  # False for a flag such as ``--loud`` (store_true)
    choices: tuple[str, ...] | None  # the values the parser accepts, if it limits them
    takes_list: bool = False  # the parsed value is a list (``nargs`` of ``*``, ``+`` or a number, or ``append``)


def _takes_list(action: argparse.Action) -> bool:
    """Whether argparse parses ``action`` into a list rather than one value.

    ``nargs`` of ``None`` or ``?`` gives one value and ``0`` gives a constant;
    any other ``nargs`` gives a list, and so does an action that appends or
    extends.
    """
    if isinstance(action, (argparse._AppendAction, argparse._AppendConstAction, argparse._ExtendAction)):
        return True
    return action.nargs not in (None, argparse.OPTIONAL, 0)


# Where a creating command's new subject gets its id. Discovery decides it once
# per command (``_creation``), from the command's subject argument and the
# machine's ``ids``.

@dataclass(frozen=True)
class FromArgument:
    """The caller gives the id, as the argument ``dest``."""

    dest: str


@dataclass(frozen=True)
class FromMachine:
    """The framework gives the id: the next one of ``ids``."""

    ids: Numbered


@dataclass(frozen=True)
class FromArgumentOrMachine:
    """The argument ``dest`` if the caller gave an id, else the framework's next one of ``ids``."""

    dest: str
    ids: Numbered


NewId = FromArgument | FromMachine | FromArgumentOrMachine


@dataclass(frozen=True)
class MovesBy:
    """A transition of a subject that exists; ``subject`` is the argument that holds its id."""

    subject: SubjectArg | NoSubjectArg


@dataclass(frozen=True)
class CreatesBy:
    """A transition that creates a subject, whose id comes from ``new_id``."""

    new_id: NewId


@dataclass(frozen=True)
class TiedTo:
    """A command tied to a transition the app's machine has, and how it reaches its subject."""

    transition: Transition
    way: MovesBy | CreatesBy


@dataclass(frozen=True)
class TiedToMissing:
    """A command tied to a transition the app's machine lacks, by that ``name``.

    The command is still a command: it runs as unusable, with the error that
    names the missing transition.
    """

    name: str
    subject: SubjectArg | NoSubjectArg


# What a command is once discovery has resolved it: ``Tied`` is gone, replaced by
# ``TiedTo`` or ``TiedToMissing``, so nothing after discovery looks a name up.
Role = Unmarked | Marked | Reads | TiedTo | TiedToMissing


def _creation(
    name: str, subject: SubjectArg | NoSubjectArg, ids: Numbered | GivenIds
) -> CreatesBy | CommandProblem:
    """The one place that decides where a creating command's new id comes from.

    It is decided from the command's form (has it an argument for the id) and
    the machine's ``ids`` alone, not from any call, so a command that can never
    get an id is a problem at discovery.
    """
    match subject, ids:
        case SubjectArg(dest=dest), GivenIds():
            return CreatesBy(FromArgument(dest))
        case SubjectArg(dest=dest), Numbered() as numbered:
            return CreatesBy(FromArgumentOrMachine(dest, numbered))
        case NoSubjectArg(), Numbered() as numbered:
            return CreatesBy(FromMachine(numbered))
        case NoSubjectArg(), GivenIds():
            return CommandProblem(
                name,
                f"command '{name}' creates a subject but nothing gives its id",
                "the machine gives new subjects no ids (GivenIds), and the command takes no id argument",
                "declare ids=Numbered(<prefix>) on the app's Machine, or give the command an "
                "argument for the id and name it in for_ai(subject=...)",
            )
        case unknown:
            assert_never(unknown)


def _tie(name: str, tied: Tied, machine: Machine) -> TiedTo | TiedToMissing | CommandProblem:
    """The one place a tied command's transition is looked up by name."""
    transition = machine.find(tied.transition)
    if transition is None:
        return TiedToMissing(tied.transition, tied.subject)
    if not transition.creates:
        return TiedTo(transition, MovesBy(tied.subject))
    match _creation(name, tied.subject, machine.ids):
        case CreatesBy() as creates:
            return TiedTo(transition, creates)
        case CommandProblem() as problem:
            return problem
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class CommandSpec:
    name: str
    help: str
    arguments: tuple[ArgumentSpec, ...]
    role: Role = Unmarked()  # what ``marker_of`` read off the class, resolved against the machine

    @property
    def transition(self) -> str | None:
        """The name of the transition the command is tied to; ``None`` when it is not tied.

        Derived from ``role``. Readers that only ask "which transition, if any"
        use this; anything that needs the subject or the transition itself
        matches on ``TiedTo`` and ``TiedToMissing``.
        """
        match self.role:
            case TiedTo(transition=transition):
                return transition.name
            case TiedToMissing(name=name):
                return name
            case Marked() | Reads() | Unmarked():
                return None
            case unknown:
                assert_never(unknown)


def subject_dest(spec: CommandSpec) -> str | None:
    """The dest of the argument holding the subject's id; ``None`` when there is none."""
    match spec.role:
        case (
            TiedTo(way=MovesBy(subject=SubjectArg(dest=dest)))
            | TiedTo(way=CreatesBy(new_id=FromArgument(dest=dest)))
            | TiedTo(way=CreatesBy(new_id=FromArgumentOrMachine(dest=dest)))
            | TiedToMissing(subject=SubjectArg(dest=dest))
        ):
            return dest
        case (
            TiedTo(way=MovesBy(subject=NoSubjectArg()))
            | TiedTo(way=CreatesBy(new_id=FromMachine()))
            | TiedToMissing(subject=NoSubjectArg())
            | Marked() | Reads() | Unmarked()
        ):
            return None
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class CommandProblem:
    """Something wrong with one command module. ``fatal`` makes the whole run unusable."""

    name: str
    what: str
    why: str
    fix: str
    fatal: bool = False


@dataclass(frozen=True)
class Discovery:
    specs: dict[str, CommandSpec]
    problems: tuple[CommandProblem, ...]

    @property
    def fatal(self) -> tuple[CommandProblem, ...]:
        return tuple(p for p in self.problems if p.fatal)


class MissingCommandClass(LookupError):
    """The module of a command defines no ``Command``."""


def find_commands(commands_dir: Path | str) -> list[str]:
    """Module names in ``commands_dir``: no packages, none starting with ``_``."""
    path = Path(commands_dir)
    if not path.is_dir():
        return []
    return _command_modules(str(path))


def _command_modules(location: str) -> list[str]:
    """The rule for a command module: no packages, none starting with ``_``.

    ``pkgutil`` lists a directory on disk and a directory inside a zip alike.
    """
    return sorted(
        info.name
        for info in pkgutil.iter_modules([location])
        if not info.ispkg and not info.name.startswith("_")
    )


# The built-in commands are the modules of ``management/commands/``, found by
# the same rule as an app's commands. The directory is the only list of them;
# this package does not import ``commands`` (which imports this module). It is
# listed through ``pkgutil`` without ``find_commands``' directory check, so an
# install inside a zip finds them too.
BUILTIN_DIR = Path(__file__).with_name("commands")
BUILTIN_NAMES: frozenset[str] = frozenset(_command_modules(str(BUILTIN_DIR)))
if not BUILTIN_NAMES:
    # Nothing could be listed (a frozen install whose importer cannot list
    # modules). Going on would drop every built-in and let an app command take a
    # built-in's name (DEC-5), so stop here instead.
    raise ImportError(f"no built-in commands found in {BUILTIN_DIR}")


def load_command_class(app_package: str, name: str) -> type[BaseCommand]:
    """Import ``<app_package>.management.commands.<name>`` and return its ``Command`` class."""
    module = importlib.import_module(f"{app_package}.management.commands.{name}")
    try:
        return module.Command  # type: ignore[no-any-return]
    except AttributeError:
        raise MissingCommandClass(name) from None


def spec_from_class(
    name: str, command: type[BaseCommand], machine: Machine
) -> CommandSpec | CommandProblem:
    """Read a CommandSpec off a command class (its parser and its ``for_ai`` mark).

    A tied command is resolved against ``machine`` here, once (``_tie``); a
    command that can never be run against it is a ``CommandProblem`` instead.
    """
    parser = command().create_parser("manage", name)
    arguments = tuple(
        ArgumentSpec(
            a.dest, tuple(a.option_strings), bool(a.required), a.help or "",
            a.nargs != 0,
            None if a.choices is None else tuple(str(c) for c in a.choices),
            _takes_list(a),
        )
        for a in parser._actions
        if a.dest not in DEFAULT_OPTION_DESTS
    )
    role: Role
    match marker_of(command):
        case Tied() as tied:
            match _tie(name, tied, machine):
                case CommandProblem() as problem:
                    return problem
                case TiedTo() | TiedToMissing() as resolved:
                    role = resolved
                case unknown:
                    assert_never(unknown)
        case Marked() | Reads() | Unmarked() as marker:
            role = marker
        case unknown:
            assert_never(unknown)
    return CommandSpec(name=name, help=command.help, arguments=arguments, role=role)


def commands_for(transition: str, specs: Mapping[str, CommandSpec]) -> tuple[CommandSpec, ...]:
    """The commands tied to ``transition``, in the order of their names.

    This is the one place that picks the command for a transition: the first of
    them is the one a next step names, and a guide lists them all.
    """
    return tuple(specs[n] for n in sorted(specs) if specs[n].transition == transition)


def return_problem(spec: CommandSpec, value: Any) -> tuple[str, str] | None:
    """R11: ``(why, fix)`` when ``handle()`` returned something the spec does not allow.

    A str or ``None`` is always fine; a dict only for a marked command.
    """
    if value is None or isinstance(value, str):
        return None
    if isinstance(value, dict) and not isinstance(spec.role, Unmarked):
        return None
    kind = type(value).__name__
    if isinstance(value, dict):
        return (
            f"handle() of '{spec.name}' returned a dict, which only a marked command may return",
            f"add the @for_ai decorator to the Command class (from {BASE_IMPORT} import for_ai), "
            "or return a str",
        )
    return (
        f"handle() of '{spec.name}' returned a {kind}; only a str or None "
        "(and a dict for a marked command) can be returned",
        "return a str, or write to self.stdout",
    )


def return_acceptable(spec: CommandSpec, value: Any) -> bool:
    return return_problem(spec, value) is None


def return_text(value: Any) -> str:
    """The text a returned value adds to the output: a true str only, else nothing."""
    return value if isinstance(value, str) and value else ""


def _is_framework_import(exc: BaseException) -> bool:
    missing = getattr(exc, "name", None) or ""
    return isinstance(exc, ImportError) and (
        missing == "django" or missing.startswith("django.")
    )


def _framework_problem(name: str, detail: str) -> CommandProblem:
    return CommandProblem(
        name,
        f"command '{name}' imports from a package this app does not have",
        detail,
        f"import BaseCommand and CommandError from {BASE_IMPORT}",
    )


def _load_problem(name: str, exc: BaseException) -> CommandProblem:
    if _is_framework_import(exc):
        return _framework_problem(name, str(exc))
    return CommandProblem(
        name,
        f"command '{name}' could not be imported",
        f"{type(exc).__name__}: {exc}",
        f"fix the error in management/commands/{name}.py",
    )


def _check_class(name: str, command: Any) -> CommandProblem | None:
    if not (isinstance(command, type) and issubclass(command, BaseCommand)):
        modules = [getattr(b, "__module__", "") or "" for b in getattr(command, "__mro__", ())]
        if any(m.split(".")[0] == "django" for m in modules):
            return _framework_problem(name, "Command does not derive from BaseCommand")
        return CommandProblem(
            name,
            f"command '{name}' has no usable Command class",
            "Command must be a class derived from BaseCommand",
            f"define class Command(BaseCommand) in management/commands/{name}.py, "
            f"with BaseCommand imported from {BASE_IMPORT}",
        )
    return None


def quiet() -> contextlib.AbstractContextManager[object]:
    """Send what a command module prints while loading to stderr, off the envelope's stdout."""
    return contextlib.redirect_stdout(sys.stderr)


def _build(
    name: str, app_package: str, machine: Machine
) -> tuple[CommandSpec | None, CommandProblem | None]:
    try:
        with quiet():
            command = load_command_class(app_package, name)
    except MissingCommandClass:
        return None, _check_class(name, None)
    except Exception as exc:  # noqa: BLE001 - a bad module must not stop discovery
        return None, _load_problem(name, exc)
    problem = _check_class(name, command)
    if problem:
        return None, problem
    try:
        with quiet():
            built = spec_from_class(name, command, machine)
    except Exception as exc:  # noqa: BLE001 - nor a bad constructor or add_arguments
        return None, CommandProblem(
            name, f"command '{name}' could not build its arguments",
            f"{type(exc).__name__}: {exc}",
            f"fix __init__ or add_arguments in management/commands/{name}.py",
        )
    match built:
        case CommandProblem() as found:
            return None, found
        case CommandSpec() as spec:
            pass
        case unknown:
            assert_never(unknown)
    match spec.role:
        case TiedTo() as tied_to:
            problem = _subject_problem(spec) or _keeps_problem(spec, tied_to)
        case TiedToMissing():
            # No transition, so no keeps to hold the command to; the run reports it.
            problem = _subject_problem(spec)
        case Marked() | Reads() | Unmarked():
            problem = None
        case unknown:
            assert_never(unknown)
    if problem is not None:
        return None, problem
    return spec, None


def _subject_problem(spec: CommandSpec) -> CommandProblem | None:
    """The subject argument ``for_ai`` names, when the command cannot use it."""
    dest = subject_dest(spec)
    if dest is None:
        return None
    name = spec.name
    arg_dests = {a.dest for a in spec.arguments}
    if dest not in arg_dests:
        return CommandProblem(
            name,
            f"command '{name}' names a subject argument it does not have",
            f"for_ai(subject={dest!r}) but add_arguments defines {sorted(arg_dests)}",
            "make subject the dest of one of the command's arguments",
        )
    subject = next(a for a in spec.arguments if a.dest == dest)
    if not subject.takes_value:
        # A subject is an id: a flag that takes no value cannot carry one, and a
        # next step could not be written back as a command line for it.
        return CommandProblem(
            name,
            f"command '{name}' names a subject argument that takes no value",
            f"for_ai(subject={dest!r}) is a flag without a value",
            "make subject an argument that takes the subject's id",
        )
    if subject.takes_list:
        # One id names one subject; a list would become the text of the list.
        return CommandProblem(
            name,
            f"command '{name}' names a subject argument that takes a list",
            f"for_ai(subject={dest!r}) is parsed into a list (nargs or append)",
            "make subject an argument that takes one id",
        )
    return None


def _keeps_problem(spec: CommandSpec, tied_to: TiedTo) -> CommandProblem | None:
    """The first name the transition keeps that this command cannot keep, as a problem.

    ``None`` when it can keep all of them. Every command tied to the transition
    is held to the transition's ``keeps``. A kept argument must be given every
    time and carry a value, so the parsed value is always what the caller gave.
    The subject is left out: the record already names it.
    """
    by_dest = {a.dest: a for a in spec.arguments}
    transition = tied_to.transition
    for kept in transition.keeps:
        argument = by_dest.get(kept)
        if argument is None:
            why = (
                f"transition '{transition.name}' keeps '{kept}' "
                f"but add_arguments defines {sorted(by_dest)}"
            )
            fix = "give the command an argument for every name the transition keeps"
        elif subject_dest(spec) == kept:
            why = f"'{kept}' is the subject, which the record already names"
            fix = "take the subject's dest out of the transition's keeps in the machine"
        elif not argument.takes_value:
            why = f"'{kept}' is a flag that takes no value"
            fix = "keep only arguments that take a value"
        elif argument.takes_list:
            why = f"'{kept}' is parsed into a list (nargs or append), and a kept value is one value"
            fix = "keep only arguments that take one value"
        elif not argument.required:
            why = f"'{kept}' is not required, so it may not be given"
            fix = "make it required (or a positional argument), or take it out of the transition's keeps"
        else:
            continue
        return CommandProblem(
            spec.name, f"command '{spec.name}' keeps an argument it cannot", why, fix
        )
    return None


def _clash(name: str) -> CommandProblem:
    return CommandProblem(
        name,
        f"command '{name}' has the name of a built-in command",
        "built-in commands cannot be replaced by an app",
        f"rename management/commands/{name}.py",
        fatal=True,
    )


def discover(app_package: str, commands_dir: Path | str, machine: Machine) -> Discovery:
    """Find and describe the commands of an app; collect problems instead of raising (R12).

    ``machine`` is the app's: each tied command is resolved against it here, once.
    """
    specs: dict[str, CommandSpec] = {}
    problems: list[CommandProblem] = []
    for name in find_commands(commands_dir):
        if name in BUILTIN_NAMES:
            problems.append(_clash(name))
            continue
        spec, problem = _build(name, app_package, machine)
        if spec is not None:
            specs[name] = spec
        if problem is not None:
            problems.append(problem)
    return Discovery(specs, tuple(problems))
