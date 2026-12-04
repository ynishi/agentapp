"""The one place where Django's vocabulary becomes an ``Outcome``.

Everything a command can do in the documented vocabulary is translated here:
what ``handle()`` returns, what was written to ``self.stdout``, a
``CommandError`` and its ``returncode``, an argparse error, any other
exception. The domain and the execution path never see those words.

The other direction, for ``call_command``, also lives here: ``caller_error``
turns an Outcome that is not ``ok`` back into the exception Django would raise.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import traceback
from dataclasses import dataclass
from typing import Any, Sequence

from agentapp.domain.outcome import ErrorInfo, Outcome, Status, exit_code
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
) -> Outcome:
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
        return _failed(spec, exc)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - any failure is unusable
        box.error = exc
        if echo_errors:
            command.stderr.write(traceback.format_exc(), ending="")
        return _raised(spec, exc)
    return _returned(spec, command, value, printed.getvalue(), box)


def _failed(spec: CommandSpec, exc: CommandError) -> Outcome:
    error = ErrorInfo(
        str(exc) or f"'{spec.name}' failed",
        f"'{spec.name}' raised CommandError",
        "read what and correct the input or the state it names",
    )
    return Outcome(
        Status.FAILED, spec.name, "", error=error, returncode=exc.returncode
    )


def _raised(spec: CommandSpec, exc: BaseException) -> Outcome:
    detail = f"{type(exc).__name__}: {exc}"
    return _unusable(spec.name, ErrorInfo(
        f"'{spec.name}' raised an unexpected exception", detail,
        f"fix the error in management/commands/{spec.name}.py; the traceback is on stderr",
    ))


def _unusable(name: str, error: ErrorInfo) -> Outcome:
    return Outcome(Status.UNUSABLE, name, "", error=error)


def _returned(
    spec: CommandSpec, command: BaseCommand, value: Any, printed: str, box: Box
) -> Outcome:
    problem = return_problem(spec, value)
    if problem is not None:
        return _unusable(spec.name, ErrorInfo(
            f"'{spec.name}' returned a value it may not", problem[0], problem[1]
        ))
    if return_text(value):
        command.stdout.write(value)
    data = value if isinstance(value, dict) else {}
    try:
        json.dumps(data, allow_nan=False)
    except (TypeError, ValueError) as exc:
        return _unusable(spec.name, ErrorInfo(
            f"'{spec.name}' returned data that is not JSON", str(exc),
            "return only dicts, lists, strings, finite numbers, booleans and None",
        ))
    box.value = value
    return Outcome(Status.OK, spec.name, "", text=command.stdout.getvalue() + printed, data=data)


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
        "finite); if the command can never parse it to one, take it out of keeps",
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
    return Outcome(Status.UNUSABLE, command, "unknown", error=error)


# The other direction, for call_command.

def caller_error(outcome: Outcome, box: Box) -> BaseException:
    """The exception ``call_command`` raises for an Outcome that is not ``ok``."""
    message, code = _message(outcome.error), exit_code(outcome)
    if outcome.status is Status.REFUSED:
        return Refused(message, returncode=code)
    if box.error is not None:
        return box.error
    return CommandError(message, returncode=code)


def _message(error: ErrorInfo | None) -> str:
    if error is None:
        return "the command did not succeed"
    return f"{error.what}: {error.why}. {error.fix}"
