"""Entry points: ``execute_from_command_line``, ``call_command`` and ``run_command``.

The entry holds no decisions. It resolves a command and its arguments, hands a
``Call`` to ``agentapp.app.run.run`` (the one execution path), and prints or
returns what comes back.

The built-in commands are the modules of ``management/commands/`` (their
names are ``registry.BUILTIN_NAMES``, read from that directory). Each is a ``Command(BaseCommand)`` whose
``plan`` gives the executor and how the run uses the ledger (see ``builtin.py``);
``_prepare_builtin`` turns it into a ``Call`` that goes through ``run`` like any
other.

Binding to an app. There is one app per run: the one whose ``manage.py`` ran.

- Command line: the app's ``manage.py`` calls
  ``execute_from_command_line(sys.argv, app="<package>")`` (a package name, or
  the imported package). The project root is the current directory; the ledger
  is ``<root>/.agentapp/<package>/ledger.jsonl``. The app's commands are in
  ``<package>/management/commands/`` and its machine is the ``MACHINE`` value
  of ``<package>/machine.py`` (none: a machine with no transitions).
- From code: ``call_command`` and ``run_command`` use the app set by
  ``with use_app("<package>"): ...``. Outside that block they raise
  ``RuntimeError``. They run the same path, so they leave records too.
  A command must not call them from inside ``handle``: the ledger lock is
  already held, and the nested run is answered ``unusable`` instead of waiting.
"""

from __future__ import annotations

import importlib
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterator, Mapping, TextIO, assert_never

from agentapp.app.run import (
    Call,
    Change,
    Changing,
    Creates,
    CreatesNamed,
    Moves,
    Plain,
    TiedExecutor,
    Unresolved,
    run,
)
from agentapp.domain.actor import Actor
from agentapp.domain.machine import AtSubject, Machine, NoSubject
from agentapp.domain.outcome import (
    AppliedRun,
    Done,
    ErrorInfo,
    FailedRun,
    OkRun,
    Outcome,
    RefusedRun,
    UnusableRun,
    exit_code,
)
from agentapp.domain.record import FieldError, Fields, Record
from agentapp.infra.runtime import Runtime, default_runtime
from agentapp.management import adapt
from agentapp.management.base import (
    UNSUPPORTED_OPTIONS,
    VERSION,
    AiContext,
    CommandError,
    CommandParser,
    Marked,
    NoSubjectArg,
    Reads,
    Refused,
    Parsed,
    SubjectArg,
    Unmarked,
    parse_call,
    refuse_unsupported_flags,
    unsupported_error,
)
from agentapp.management.builtin import BuiltinContext
from agentapp.management.commands import builtin_class, builtin_specs
from agentapp.management.contract import Launch, Launched, NoLaunch
from agentapp.management.envelope import dumps, envelope
from agentapp.management.registry import (
    BUILTIN_NAMES,
    CommandSpec,
    CreatesBy,
    Discovery,
    FromArgument,
    FromArgumentOrMachine,
    FromMachine,
    MovesBy,
    TiedTo,
    TiedToMissing,
    discover,
    load_command_class,
    quiet,
    subject_dest,
)

__all__ = [
    "App", "AppError", "Binding", "CommandError", "Refused",
    "call_command", "execute_from_command_line", "load_app", "run_command",
    "run_from_argv", "use_app",
]

HELP_SENTENCES: tuple[str, ...] = (
    "Standard output is one JSON object; what a command writes with self.stdout is in its 'text'.",
    "Every run is recorded in the app's ledger, whatever its outcome.",
    "Import from agentapp.management.base, not from django.",
    "There is one app: the one whose manage.py ran.",
)
HELP_WORDS = ("help", "--help", "-h")


class AppError(Exception):
    """The app named at the entry point cannot be loaded."""


@dataclass(frozen=True)
class App:
    package: str
    directory: Path
    machine: Machine
    summary: str = ""  # the first line of the package's docstring; the package name if none

    @property
    def commands_dir(self) -> Path:
        return self.directory / "management" / "commands"


@dataclass(frozen=True)
class Binding:
    """The app, how to reach its ledger and the clock, and the program name for usage text.

    ``launch`` says where the app was started, so a next step can hand a human
    a line that runs from the right place. It is a ``Launch`` only when this
    binding built the runtime itself, because only then is the ledger known to
    be under the root the launch names; otherwise it is ``NoLaunch``.
    """

    app: App
    runtime: Runtime
    prog: str
    launch: Launched


def load_app(app: str | ModuleType | App, machine: Machine | None = None) -> App:
    """The App for a package name or module. ``machine`` overrides ``machine.py``."""
    if isinstance(app, App):
        return app
    package = app if isinstance(app, str) else app.__name__
    try:
        with quiet():
            module = importlib.import_module(package)
            directory = Path(next(iter(module.__path__)))
            return App(
                package, directory, machine or _load_machine(package), _summary(module, package)
            )
    except Exception as exc:  # noqa: BLE001 - any error in the app's own code
        raise AppError(f"{type(exc).__name__}: {exc}") from exc


def _summary(module: ModuleType, package: str) -> str:
    """The first line of the package's docstring, or the package name when it has none."""
    lines = (module.__doc__ or "").strip().splitlines()
    return lines[0].strip() if lines else package


def _load_machine(package: str) -> Machine:
    try:
        module = importlib.import_module(f"{package}.machine")
    except ModuleNotFoundError as exc:
        if exc.name == f"{package}.machine":
            return Machine((), ())
        raise
    found = module.MACHINE
    if not isinstance(found, Machine):
        raise TypeError(f"{package}.machine.MACHINE is a {type(found).__name__}, not a Machine")
    return found


def _binding(
    app: str | ModuleType | App,
    root: Path | None,
    runtime: Runtime | None,
    machine: Machine | None,
    environ: Mapping[str, str] | None,
    prog: str = "manage.py",
    argv0: str | None = None,
) -> Binding:
    """Bind an app. ``argv0`` is how the process was started; a file there is the entry script.

    The one place a ``Launch`` or a ``NoLaunch`` is decided: where the app was
    started is known only when the runtime is built here and the process was
    started from a file.
    """
    loaded = load_app(app, machine)
    launch: Launched = NoLaunch()
    if runtime is None:
        where = root or Path.cwd()
        runtime = default_runtime(where, loaded.package, loaded.directory, environ)
        if argv0 is not None and Path(argv0).is_file():
            launch = Launch(Path(argv0).resolve(), where.resolve())
    return Binding(loaded, runtime, prog, launch)


_current: Binding | None = None


@contextmanager
def use_app(
    app: str | ModuleType | App,
    *,
    root: Path | None = None,
    runtime: Runtime | None = None,
    machine: Machine | None = None,
    environ: Mapping[str, str] | None = None,
) -> Iterator[Binding]:
    """Bind ``call_command`` and ``run_command`` to an app for the ``with`` block."""
    global _current
    previous = _current
    _current = _binding(app, root, runtime, machine, environ)
    try:
        yield _current
    finally:
        _current = previous


# Resolving a command (steps 1 and 2).

@dataclass(frozen=True)
class _Prepared:
    call: Call | None  # None: nothing to run (--help or --version of a command)
    box: adapt.Box
    exit_code: int = 0
    # The app's commands, for the envelope's next steps; empty when none were found.
    specs: Mapping[str, CommandSpec] = field(default_factory=dict)


def _resolve(binding: Binding, name: str) -> tuple[Discovery, CommandSpec | None, ErrorInfo | None]:
    discovery = discover(binding.app.package, binding.app.commands_dir, binding.app.machine)
    if discovery.fatal:
        return discovery, None, adapt.problem_error(discovery.fatal[0])
    if name in BUILTIN_NAMES:
        return discovery, None, None  # a built-in: _prepare_builtin takes it from here
    if name in discovery.specs:
        return discovery, discovery.specs[name], None
    for problem in discovery.problems:
        if problem.name == name:
            return discovery, None, adapt.problem_error(problem)
    known = sorted(discovery.specs) + sorted(BUILTIN_NAMES)
    return discovery, None, adapt.unknown_command(name, known)


def _prepare(
    binding: Binding,
    name: str,
    record_args: tuple[str, ...],
    parse: Callable[[CommandParser], Parsed],
    stdout: TextIO | None,
    stderr: TextIO | None,
    echo_errors: bool,
) -> _Prepared:
    discovery, spec, error = _resolve(binding, name)
    prepared = _prepare_resolved(
        binding, discovery, spec, error, name, record_args, parse, stdout, stderr, echo_errors
    )
    return replace(prepared, specs=discovery.specs)


def _prepare_resolved(
    binding: Binding,
    discovery: Discovery,
    spec: CommandSpec | None,
    error: ErrorInfo | None,
    name: str,
    record_args: tuple[str, ...],
    parse: Callable[[CommandParser], Parsed],
    stdout: TextIO | None,
    stderr: TextIO | None,
    echo_errors: bool,
) -> _Prepared:
    box = adapt.Box()
    if error is not None:
        return _Prepared(Call(name, record_args, Unresolved(error)), box)
    if spec is None:
        return _prepare_builtin(binding, discovery, name, record_args, parse, box)
    try:
        with quiet():
            command = load_command_class(binding.app.package, name)(stdout=stdout, stderr=stderr)
            parser = command.create_parser(binding.prog, name)
    except Exception as exc:  # noqa: BLE001 - e.g. an __init__ without stdout and stderr
        box.error = exc
        return _Prepared(Call(name, record_args, Unresolved(adapt.construct_error(name, exc))), box)
    read = _parse(name, record_args, parser, parse, box)
    if isinstance(read, _Prepared):
        return read
    parsed = read.options

    def execute(actor: Actor, records: tuple[Record, ...]) -> Done | FailedRun | UnusableRun:
        context = AiContext(actor, NoSubject(), records)
        return adapt.execute(spec, command, parsed, context, box, echo_errors)

    def execute_tied(
        actor: Actor, target: AtSubject, records: tuple[Record, ...]
    ) -> Done | FailedRun | UnusableRun:
        context = AiContext(actor, target, records)
        return adapt.execute(spec, command, parsed, context, box, echo_errors)

    body: Unresolved | Plain | Changing
    match spec.role:
        case Unmarked() | Marked() | Reads():
            body = Plain(execute)
        case TiedTo() | TiedToMissing() as tied:
            dest = subject_dest(spec)
            flag = next((a.flags[0] for a in spec.arguments if a.dest == dest and a.flags), None)
            body = _tied_body(name, tied, read, execute_tied, flag)
        case unknown:
            assert_never(unknown)
    return _Prepared(Call(name, record_args, body), box)


def _given_id(name: str, read: Parsed, dest: str) -> str | Unresolved:
    """The id the caller gave in the argument ``dest``: ``''`` when it gave none or an empty one."""
    value = read.options.get(dest)
    if isinstance(value, (list, tuple, set, frozenset, dict)):
        # Discovery refuses a subject argument parsed into a list, but a
        # keyword from code (or a ``type=``) can still give one: one id
        # names one subject, and the text of a list names none.
        return Unresolved(adapt.subject_not_one_error(name, dest))
    return "" if value is None else str(value)


def _tied_body(
    name: str,
    tied: TiedTo | TiedToMissing,
    read: Parsed,
    execute: TiedExecutor,
    subject_flag: str | None = None,
) -> Unresolved | Changing:
    """The one place that decides what a tied command changes, in this order.

    The transition first: discovery has already looked it up by name, so a
    ``TiedToMissing`` is the machine lacking it, and that is reported before
    anything else. Then the kept values (the transition's ``keeps``;
    ``Fields.of`` judges them), then the id the caller gave, fitted to how
    discovery decided the command gets its subject (``way``). ``subject_flag``
    is the option string of the subject argument (``None`` for a positional
    one), for the error that asks the caller for the id.

    An empty id names no subject: it is as if it were not given. A subject ''
    would never be found again (``fold`` is skipped for it), so it could be
    created twice.
    """
    match tied:
        case TiedToMissing(name=missing):
            return Unresolved(adapt.missing_transition_error(name, missing))
        case TiedTo(transition=transition, way=way):
            pass
        case unknown:
            assert_never(unknown)
    try:
        fields = Fields.of({kept: read.values.get(kept) for kept in transition.keeps})
    except FieldError as exc:  # whether a value may be kept is Fields.of's call, not ours
        return Unresolved(adapt.fields_error(name, exc))
    change: Change
    match way:
        case MovesBy(subject=NoSubjectArg()):
            return Unresolved(adapt.no_subject_error(name, transition.name))
        case MovesBy(subject=SubjectArg(dest=dest)):
            given = _given_id(name, read, dest)
            if isinstance(given, Unresolved):
                return given
            if not given:
                return Unresolved(adapt.subject_not_given_error(name, dest, subject_flag))
            change = Moves(transition, given, fields)
        case CreatesBy(new_id=FromArgument(dest=dest)):
            given = _given_id(name, read, dest)
            if isinstance(given, Unresolved):
                return given
            if not given:
                # Nothing gives this command's new id but the caller: the
                # caller's to fix, not the app's.
                return Unresolved(adapt.new_id_not_given_error(name, dest, subject_flag))
            change = CreatesNamed(transition, given, fields)
        case CreatesBy(new_id=FromMachine(ids=ids)):
            change = Creates(transition, ids, fields)
        case CreatesBy(new_id=FromArgumentOrMachine(dest=dest, ids=ids)):
            given = _given_id(name, read, dest)
            if isinstance(given, Unresolved):
                return given
            change = (
                CreatesNamed(transition, given, fields) if given
                else Creates(transition, ids, fields)
            )
        case unknown:
            assert_never(unknown)
    return Changing(execute, change)


def _parse(
    name: str,
    record_args: tuple[str, ...],
    parser: CommandParser,
    parse: Callable[[CommandParser], Parsed],
    box: adapt.Box,
) -> Parsed | _Prepared:
    """The parsed arguments, or a ``_Prepared`` that ends the run early (help, bad arguments)."""
    try:
        return parse(parser)
    except SystemExit as exc:
        if not exc.code:
            return _Prepared(None, box)
        error = adapt.argument_error(name, exc)
    except (CommandError, TypeError) as exc:
        box.error = exc
        error = adapt.argument_error(name, exc)
    return _Prepared(Call(name, record_args, Unresolved(error)), box)


def _prepare_builtin(
    binding: Binding,
    discovery: Discovery,
    name: str,
    record_args: tuple[str, ...],
    parse: Callable[[CommandParser], Parsed],
    box: adapt.Box,
) -> _Prepared:
    """A built-in is run through the same path as an app command, with its own executor."""
    command = builtin_class(name)()
    parser = command.create_parser(binding.prog, name)
    read = _parse(name, record_args, parser, parse, box)
    if isinstance(read, _Prepared):
        return read
    parsed = read.options
    hasher = binding.runtime.hasher
    context = BuiltinContext(
        binding.app.machine, discovery.specs, builtin_specs(), binding.launch,
        hasher.app_version, binding.app.package, binding.app.summary or binding.app.package,
    )
    try:
        plan = command.plan(context, parsed)
    except CommandError as exc:
        box.error = exc
        return _Prepared(Call(name, record_args, Unresolved(adapt.argument_error(name, exc))), box)
    return _Prepared(Call(name, record_args, Plain(plan.execute, plan.ledger)), box)


# The command line.

def _cli_parser(rest: list[str]) -> Callable[[CommandParser], Parsed]:
    def parse(parser: CommandParser) -> Parsed:
        refuse_unsupported_flags(rest)
        return Parsed.same(vars(parser.parse_args(rest)))

    return parse


def help_text(binding: Binding) -> str:
    """The four sentences, then the commands: the machine's order first, then built-ins."""
    discovery = discover(binding.app.package, binding.app.commands_dir, binding.app.machine)
    order = {t.name: i for i, t in enumerate(binding.app.machine.transitions)}
    specs = discovery.specs
    names = sorted(specs, key=lambda n: (order.get(specs[n].transition or "", len(order)), n))
    builtins = [(n, builtin_class(n)) for n in sorted(BUILTIN_NAMES)]
    lines = [f"usage: {binding.prog} <command> [options]", "", *HELP_SENTENCES, "", "Commands:"]
    lines += [f"  {n:<12} {specs[n].help}".rstrip() for n in names]
    lines += [f"  {n:<12} {c.help} (built-in)" for n, c in builtins]
    lines += [f"  {p.name:<12} (unusable: {p.what})" for p in discovery.problems]
    return "\n".join(lines)


def run_from_argv(
    argv: list[str] | None = None,
    *,
    app: str | ModuleType | App,
    root: Path | None = None,
    runtime: Runtime | None = None,
    machine: Machine | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Run one command line and return the exit code. Prints the envelope on stdout."""
    args = list(sys.argv if argv is None else argv)
    rest = args[1:]
    try:
        binding = _binding(
            app, root, runtime, machine, environ,
            Path(args[0]).name if args else "manage.py", args[0] if args else None,
        )
    except AppError as exc:
        # No app is bound, so there are no next steps and no place it was started.
        failed = adapt.bare_outcome(rest[0] if rest else "", adapt.app_error(str(exc)))
        return _emit(failed, {}, NoLaunch())
    if not rest or rest[0] in HELP_WORDS:
        print(help_text(binding))
        return 0
    if rest[0] == "--version":
        print(VERSION)
        return 0
    prepared = _prepare(
        binding, rest[0], tuple(rest[1:]), _cli_parser(rest[1:]), None, sys.stderr, True
    )
    if prepared.call is None:
        return prepared.exit_code
    outcome = run(prepared.call, binding.app.machine, binding.runtime)
    return _emit(outcome, prepared.specs, binding.launch)


def _emit(outcome: Outcome, specs: Mapping[str, CommandSpec], launch: Launched) -> int:
    print(dumps(envelope(outcome, specs, launch)))
    sys.stdout.flush()
    return exit_code(outcome.result)


def execute_from_command_line(
    argv: list[str] | None = None, *, app: str | ModuleType | App, **kwargs: Any
) -> None:
    """The entry point of an app's ``manage.py``; exits with the run's exit code."""
    sys.exit(run_from_argv(argv, app=app, **kwargs))


# From code.

def _api_call(
    name: str, args: tuple[Any, ...], options: dict[str, Any]
) -> tuple[Outcome | None, adapt.Box]:
    if _current is None:
        raise RuntimeError("no app is bound; use 'with use_app(<package>):' first")
    binding = _current
    stdout, stderr = options.pop("stdout", None), options.pop("stderr", None)
    record_args = tuple(str(a) for a in args) + tuple(
        f"--{k.replace('_', '-')}={v}" for k, v in sorted(options.items())
    )

    def parse(parser: CommandParser) -> Parsed:
        unsupported = [k for k in options if k.replace("-", "_") in UNSUPPORTED_OPTIONS]
        if unsupported:
            raise unsupported_error(unsupported[0])
        refuse_unsupported_flags(args)
        return parse_call(parser, args, options)

    prepared = _prepare(binding, name, record_args, parse, stdout, stderr, False)
    if prepared.call is None:
        return None, prepared.box
    return run(prepared.call, binding.app.machine, binding.runtime), prepared.box


def run_command(name: str, *args: Any, **options: Any) -> Outcome:
    """Run a command through the one path and return its Outcome (never raises for a status).

    What the run did is ``outcome.result``: match on it (``OkRun``,
    ``AppliedRun``, ``RefusedRun``, ``FailedRun``, ``UnusableRun``) to read its
    text, data, state change or error; only an ``AppliedRun`` changed a
    subject's state. ``--help`` or ``--version`` in ``args`` runs nothing and
    leaves no record; the result is then an empty ``OkRun`` with no record
    number.
    """
    outcome, _ = _api_call(name, args, options)
    if outcome is not None:
        return outcome
    return Outcome(name, "unknown", OkRun("", {}))


def call_command(name: str, *args: Any, **options: Any) -> Any:
    """Django's ``call_command``, through the one path: a record is left.

    Returns what ``handle()`` returned. A refusal raises ``Refused``; an
    argument error raises ``CommandError("Error: ...")``; a ``CommandError`` or
    another exception from ``handle()`` is raised again as it was.
    """
    outcome, box = _api_call(name, args, options)
    if outcome is None:
        return box.value
    match outcome.result:
        case OkRun() | AppliedRun():
            return box.value
        case RefusedRun() | FailedRun() | UnusableRun() as failed:
            raise adapt.caller_error(failed, box)
        case unknown:
            assert_never(unknown)
