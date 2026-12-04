"""The form of a command: the words that run it and the arguments it takes.

A next step names a transition; what a caller has to type to take it depends on
the command the app ties to that transition, and that is read off the command's
``CommandSpec``. ``command_line`` is the one place that does this, so a caller
(the envelope, a guide, an emitter of hooks) gets the full argument list and
which parts it must fill in, and never parses a command string again.

A word is one of three things, because each is handled differently by a caller:

- ``Literal``: text to type as it is (the command name, a flag).
- ``Slot``: a value the caller must supply, named by the parameter it fills.
- ``SubjectWord``: the id of the subject the step acts on, which is already known.

``hand_off`` writes the same words as one line for a person to paste.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from agentapp.domain.actor import ActorKind, actor_text
from agentapp.infra.actor_env import ENV_VAR
from agentapp.management.registry import ArgumentSpec, CommandSpec, commands_for

# How a person starts the app: the interpreter and its flags, then the entry script.
HAND_OFF_PREFIX: tuple[str, ...] = ("python3", "-I")

# The name of the slot a person fills with their own name in a hand-off line.
HUMAN_NAME = "name"


@dataclass(frozen=True)
class Literal:
    text: str


@dataclass(frozen=True)
class Slot:
    param: str


@dataclass(frozen=True)
class SubjectWord:
    value: str


Word = Literal | Slot | SubjectWord


@dataclass(frozen=True)
class Positional:
    name: str
    required: bool
    help: str
    choices: tuple[str, ...] | None


@dataclass(frozen=True)
class OptionParam:
    name: str
    flag: str
    required: bool
    takes_value: bool
    help: str
    choices: tuple[str, ...] | None


Param = Positional | OptionParam


@dataclass(frozen=True)
class CommandLine:
    """The command that takes a transition, as the words to run and the params it accepts.

    ``words`` follow ``name`` and hold only what must be given: the required
    arguments. ``params`` describe every argument, required or not. ``subject``
    is the subject id the line is for, and the one ``SubjectWord`` in ``words``
    holds it; with no subject there is none.
    """

    name: str
    subject: str | None
    words: tuple[Word, ...]
    params: tuple[Param, ...]

    def __post_init__(self) -> None:
        found = [w for w in self.words if isinstance(w, SubjectWord)]
        expected = [] if self.subject is None else [SubjectWord(self.subject)]
        if found != expected:
            raise ValueError(
                f"a command line for subject {self.subject!r} needs exactly "
                f"{len(expected)} subject word(s) of that value, got {found!r}"
            )

    @property
    def command(self) -> str:
        """The short form people read: the name and, when there is one, the subject."""
        return self.name if self.subject is None else f"{self.name} {self.subject}"


@dataclass(frozen=True)
class Launch:
    """Where the app was started: its entry script, and the project root it runs in.

    ``root`` is the directory the ledger is kept under, so a command run from
    there reaches the same ledger.
    """

    entry: Path
    root: Path


def _param(arg: ArgumentSpec) -> Param:
    if not arg.flags:
        return Positional(arg.dest, arg.required, arg.help, arg.choices)
    return OptionParam(
        arg.dest, arg.flags[0], arg.required, arg.takes_value, arg.help, arg.choices
    )


def _value(arg: ArgumentSpec, spec: CommandSpec, subject: str | None) -> Word:
    if subject is not None and arg.dest == spec.subject_arg:
        return SubjectWord(subject)
    return Slot(arg.dest)


def _given(arg: ArgumentSpec, spec: CommandSpec, subject: str | None) -> bool:
    """The argument goes in the words: it is required, or it holds the subject we know."""
    return arg.required or (subject is not None and arg.dest == spec.subject_arg)


def command_line(
    transition: str, subject: str | None, specs: Mapping[str, CommandSpec]
) -> CommandLine:
    """The command line that takes ``transition`` for ``subject``.

    The command is the first one tied to the transition, by name. Its words are
    the positional arguments in the order they were declared, then the required
    options. A transition no command takes is named as it is, with no words.
    """
    found = commands_for(transition, specs)
    if not found:
        return CommandLine(transition, None, (), ())
    spec = found[0]
    # A command with no subject argument has nowhere to put a subject id.
    subject = subject if spec.subject_arg is not None else None
    given = [a for a in spec.arguments if _given(a, spec, subject)]
    words: list[Word] = [_value(a, spec, subject) for a in given if not a.flags]
    for arg in given:
        if arg.flags:
            words.append(Literal(arg.flags[0]))
            if arg.takes_value:
                words.append(_value(arg, spec, subject))
    return CommandLine(spec.name, subject, tuple(words), tuple(_param(a) for a in spec.arguments))


def _text(word: Word) -> str:
    """One word as it is typed. A slot is left as ``<param>``, for the reader to replace."""
    if isinstance(word, Slot):
        return f"<{word.param}>"
    text = word.value if isinstance(word, SubjectWord) else word.text
    return shlex.quote(text)


def hand_off(line: CommandLine, launch: Launch) -> str:
    """One line a person can run: from the project root, as themselves, the command.

    The person's name is a slot because the caller does not choose who the
    human is; it is their decision, and only they may put it there.
    """
    actor = _text(Literal(f"{ENV_VAR}={actor_text(ActorKind.HUMAN, '')}")) + _text(Slot(HUMAN_NAME))
    run = [
        *(Literal(p) for p in HAND_OFF_PREFIX),
        Literal(str(launch.entry)),
        Literal(line.name),
        *line.words,
    ]
    return f"cd {_text(Literal(str(launch.root)))} && {actor} " + " ".join(_text(w) for w in run)
