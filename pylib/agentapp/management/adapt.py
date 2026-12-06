"""The one place where Django's vocabulary becomes a domain result.

Everything a command can do in the documented vocabulary is translated here:
what ``handle()`` returns, what was written to ``self.stdout``, a
``CommandError`` and its ``returncode``, an argparse error, any other
exception. The domain and the execution path never see those words. The
executor says only what the command did (``Done``, ``FailedRun`` or
``UnusableRun``); ``run`` makes the ``Outcome``.

The other direction, for ``call_command``, also lives here: ``caller_error``
turns a result that is not ``ok`` back into the exception Django would raise.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import traceback
from dataclasses import dataclass
from typing import Any, Sequence, assert_never

from agentapp.domain.outcome import (
    Done,
    ErrorInfo,
    FailedRun,
    Outcome,
    RefusedRun,
    UnusableRun,
    exit_code,
)
from agentapp.domain.record import FieldError
from agentapp.management.base import AiContext, BaseCommand, CommandError, Refused
from agentapp.management.registry import (
    BASE_IMPORT,
    CommandProblem,
    CommandSpec,
    return_problem,
    return_text,
)


@dataclass
class Box:
    """What a run leaves for ``call_command``: ``handle()``'s value and the error to re-raise."""

    value: Any = None
    error: BaseException | None = None


def execute(
    spec: CommandSpec,
    command: BaseCommand,
    parsed: dict[str, Any],
    context: AiContext,
    box: Box,
    echo_errors: bool,
) -> Done | FailedRun | UnusableRun:
    """Call ``handle`` and translate the result. Never raises.

    Anything the command ``print``s is taken into ``text`` as well, so that
    standard output carries the envelope and nothing else (R9). With
    ``echo_errors`` an error is also written to the command's stderr, as Django
    does on the command line.
    """
    command.attach_ai(context)
    options = dict(parsed)
    args = options.pop("args", ())
    printed = io.StringIO()
    try:
        with contextlib.redirect_stdout(printed):
            value = command.handle(*args, **options)
    except CommandError as exc:
        box.error = exc
        if echo_errors:
            command.stderr.write(f"CommandError: {exc}")
        return _failed(spec, exc, command.stdout.getvalue() + printed.getvalue())
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - any failure is unusable
        box.error = exc
        if echo_errors:
            command.stderr.write(traceback.format_exc(), ending="")
        return _raised(spec, exc)
    return _returned(spec, command, value, printed.getvalue(), box)


def _failed(spec: CommandSpec, exc: CommandError, text: str) -> FailedRun:
    """A ``CommandError``, with what the command wrote before it raised."""
    error = ErrorInfo(
        str(exc) or f"'{spec.name}' failed",
        f"'{spec.name}' raised CommandError",
        "read what and correct the input or the state it names",
    )
    return FailedRun(error, exc.returncode, text=text)


def _raised(spec: CommandSpec, exc: BaseException) -> UnusableRun:
    detail = f"{type(exc).__name__}: {exc}"
    return UnusableRun(ErrorInfo(
        f"'{spec.name}' raised an unexpected exception", detail,
        f"fix the error in management/commands/{spec.name}.py; the traceback is on stderr",
    ))


def _returned(
    spec: CommandSpec, command: BaseCommand, value: Any, printed: str, box: Box
) -> Done | UnusableRun:
    problem = return_problem(spec, value)
    if problem is not None:
        return UnusableRun(ErrorInfo(
            f"'{spec.name}' returned a value it may not", problem[0], problem[1]
        ))
    if return_text(value):
        command.stdout.write(value)
    data = value if isinstance(value, dict) else {}
    try:
        # Checked as the envelope is written (``sort_keys``), so data whose keys
        # cannot be sorted together (an int and a str) is refused here, not after
        # the run is recorded.
        json.dumps(data, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        return UnusableRun(ErrorInfo(
            f"'{spec.name}' returned data that is not JSON", str(exc),
            "return only dicts, lists, strings, finite numbers, booleans and None",
        ))
    box.value = value
    return Done(command.stdout.getvalue() + printed, data)


# Errors found before the lock is taken (steps 1 and 2).

def problem_error(problem: CommandProblem) -> ErrorInfo:
    return ErrorInfo(problem.what, problem.why, problem.fix)


def unknown_command(name: str, known: Sequence[str]) -> ErrorInfo:
    close = difflib.get_close_matches(name, known, n=3)
    hint = f"did you mean: {', '.join(close)}?" if close else f"commands: {', '.join(known)}"
    return ErrorInfo(f"unknown command '{name}'", "no such command in this app", hint)


def argument_error(name: str, exc: BaseException) -> ErrorInfo:
    message = str(exc)
    if message.startswith("Error: "):
        message = message[len("Error: "):]
    return ErrorInfo(
        f"the arguments of '{name}' are wrong", message,
        f"run '{name} --help' to see the arguments",
    )


def fields_error(name: str, exc: FieldError) -> ErrorInfo:
    """A kept argument whose value a record cannot hold (the rule is ``Fields.of``'s).

    The value may be the caller's (``nan`` on the command line, ``None`` from
    code) or the command's (an argument that parses to a list), so the fix
    names both.
    """
    return ErrorInfo(
        f"'{name}' cannot keep the argument '{exc.name}'", exc.why,
        f"give '{exc.name}' a scalar value (a str, int, float or bool; a float must be "
        "finite); if the command can never parse it to one, take it out of the "
        "transition's keeps in the machine",
    )


def missing_transition_error(name: str, transition: str) -> ErrorInfo:
    """The command is tied to a transition the app's machine does not have."""
    return ErrorInfo(
        f"'{name}' is tied to the transition '{transition}', which the machine lacks",
        "the app's machine and its commands disagree",
        f"add '{transition}' to the machine, or tie '{name}' to a transition it has",
    )


def no_subject_error(name: str, transition: str) -> ErrorInfo:
    """The command's transition moves a subject, and the call names none."""
    return ErrorInfo(
        f"'{name}' changes '{transition}' but names no subject",
        "a transition that does not create a subject needs one",
        f"tie '{name}' to the argument that holds the subject's id",
    )


def subject_not_given_error(name: str, dest: str, flag: str | None = None) -> ErrorInfo:
    """The command moves a subject, and the caller gave no id (or an empty one) for it.

    ``flag`` is the option string on the command line; from code the keyword
    is ``dest``, so an option names both.
    """
    where = dest if flag is None else f"{flag} ({dest} from code)"
    return ErrorInfo(
        f"'{name}' needs the id of the subject it changes",
        f"{dest} was not given, or was empty",
        f"give {where} the id of an existing subject; status lists them",
    )


def new_id_not_given_error(name: str, dest: str, flag: str | None = None) -> ErrorInfo:
    """The command creates a subject whose id only the caller gives, and it gave none (or an empty one)."""
    where = dest if flag is None else f"{flag} ({dest} from code)"
    return ErrorInfo(
        f"'{name}' needs the id of the subject it creates",
        f"{dest} was not given, or was empty, and the app's machine gives new subjects no ids",
        f"give {where} an id that no subject has yet; status lists the ones taken",
    )


def subject_not_one_error(name: str, dest: str) -> ErrorInfo:
    """The subject argument holds a collection, where one id names one subject."""
    return ErrorInfo(
        f"'{name}' needs one id for the subject it changes",
        f"{dest} holds a list or other collection, not one id",
        f"give {dest} one id (a string)",
    )


def construct_error(name: str, exc: BaseException) -> ErrorInfo:
    return ErrorInfo(
        f"command '{name}' could not be set up", f"{type(exc).__name__}: {exc}",
        f"fix __init__ or add_arguments in management/commands/{name}.py; "
        "__init__ must accept stdout and stderr",
    )


def app_error(detail: str) -> ErrorInfo:
    return ErrorInfo(
        "the app could not be loaded", detail,
        f"check the package name and its machine.py; commands import from {BASE_IMPORT}",
    )


def bare_outcome(command: str, error: ErrorInfo) -> Outcome:
    """An unusable Outcome for a run that never reached the execution path."""
    return Outcome(command, "unknown", UnusableRun(error))


# The other direction, for call_command.

def caller_error(result: RefusedRun | FailedRun | UnusableRun, box: Box) -> BaseException:
    """The exception ``call_command`` raises for a result that is not ``ok``."""
    message, code = _message(result.error), exit_code(result)
    match result:
        case RefusedRun():
            return Refused(message, returncode=code)
        case FailedRun() | UnusableRun():
            if box.error is not None:
                return box.error
            return CommandError(message, returncode=code)
        case unknown:
            assert_never(unknown)


def _message(error: ErrorInfo) -> str:
    return f"{error.what}: {error.why}. {error.fix}"
