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

``AppContract`` is the one typed description of what an app offers: its states,
its transitions (each with the command that takes it and ``Who`` may), its
other commands and the rule for naming the actor. ``app_contract`` is the only
builder; ``guide`` and the emitters (skill, agents, hook) read it and never
look at the machine and the commands again. ``hand_off_line`` is the one place
that decides whether a line can be handed to a person.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, assert_never

from agentapp.domain.actor import ActorKind, actor_text, human_only
from agentapp.domain.machine import Machine, work_order
from agentapp.infra.actor_env import ENV_VAR
from agentapp.management.base import Marked, Reads, Unmarked
from agentapp.management.registry import (
    ArgumentSpec,
    CommandSpec,
    CreatesBy,
    FromArgument,
    TiedTo,
    TiedToMissing,
    commands_for,
    subject_dest,
)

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


def _value(arg: ArgumentSpec, dest: str | None, subject: str | None) -> Word:
    if subject is not None and arg.dest == dest:
        return SubjectWord(subject)
    return Slot(arg.dest)


def _given(arg: ArgumentSpec, dest: str | None, subject: str | None, asks_id: bool) -> bool:
    """The argument goes in the words: it is required, or it holds the subject we know,
    or it holds a new id that only the caller can give (``asks_id``)."""
    return arg.required or (arg.dest == dest and (subject is not None or asks_id))


def _asks_for_id(spec: CommandSpec) -> bool:
    """A creating command whose new id comes only from its argument: a call without it is unusable."""
    match spec.role:
        case TiedTo(way=CreatesBy(new_id=FromArgument())):
            return True
        case TiedTo() | TiedToMissing() | Marked() | Reads() | Unmarked():
            return False
        case unknown:
            assert_never(unknown)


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
    return _line_of(found[0], subject)


def _line_of(spec: CommandSpec, subject: str | None) -> CommandLine:
    """The command line of one command: used for the command a transition names,
    and for a command that takes no transition."""
    # A command with no subject argument has nowhere to put a subject id.
    dest = subject_dest(spec)
    subject = subject if dest is not None else None
    asks_id = _asks_for_id(spec)
    given = [a for a in spec.arguments if _given(a, dest, subject, asks_id)]
    words: list[Word] = [_value(a, dest, subject) for a in given if not a.flags]
    for arg in given:
        if arg.flags:
            words.append(Literal(arg.flags[0]))
            if arg.takes_value:
                words.append(_value(arg, dest, subject))
    return CommandLine(spec.name, subject, tuple(words), tuple(_param(a) for a in spec.arguments))


def slot_text(param: str) -> str:
    """A slot as it is typed: ``"<param>"``, for the reader to replace inside the quotes.

    The quotes stay when the reader puts a value with spaces in place of
    ``<param>``, so the value stays one argument. They are double quotes, so
    ``$``, a backtick, a backslash and ``"`` in the value still need a
    backslash before each. This is the one place a slot of a command line becomes text (the
    actor forms, such as ``human:<name>``, are written elsewhere).
    """
    return f'"<{param}>"'


def word_text(word: Word) -> str:
    """One word as it is typed: a slot by ``slot_text``, anything else quoted for the shell."""
    if isinstance(word, Slot):
        return slot_text(word.param)
    text = word.value if isinstance(word, SubjectWord) else word.text
    return shlex.quote(text)


def hand_off(line: CommandLine, launch: Launch) -> str:
    """One line a person can run: from the project root, as themselves, the command.

    The person's name is a slot because the caller does not choose who the
    human is; it is their decision, and only they may put it there.
    """
    actor = word_text(Literal(f"{ENV_VAR}={actor_text(ActorKind.HUMAN, '')}")) + word_text(Slot(HUMAN_NAME))
    run = [
        *(Literal(p) for p in HAND_OFF_PREFIX),
        Literal(str(launch.entry)),
        Literal(line.name),
        *line.words,
    ]
    return f"cd {word_text(Literal(str(launch.root)))} && {actor} " + " ".join(word_text(w) for w in run)


# Who may take a transition, and whether a person can be handed a line for it.

@dataclass(frozen=True)
class PersonLine:
    """The line a person can run to take the transition."""

    text: str


@dataclass(frozen=True)
class NoLaunch:
    """Where the app was started is not known: it was not started from its entry
    script, or the caller supplied the runtime. As a hand-off: no line, because
    where to run it is unknown."""


# Where the app was started, if that is known. ``management._binding`` makes it,
# once per binding.
Launched = Launch | NoLaunch


@dataclass(frozen=True)
class NoCommand:
    """No line: no command takes the transition."""


HandOff = PersonLine | NoLaunch | NoCommand


@dataclass(frozen=True)
class HumanOnly:
    """Only a person may take it; ``hand_off`` says whether a line can be given."""

    hand_off: HandOff


@dataclass(frozen=True)
class Open:
    """Not human only: these kinds of actor may take it."""

    actors: frozenset[ActorKind]


Who = HumanOnly | Open


def hand_off_line(
    line: CommandLine,
    specs: Mapping[str, CommandSpec],
    launch: Launched,
    transition: str,
) -> HandOff:
    """Whether a line can be handed to a person for ``transition``, and the line if so.

    This is the one place that decides it: the step in an envelope and the
    contract of an app read the same answer. ``line`` is the command line of
    the command that takes the transition. Whether the transition is a
    person's at all is not decided here (see ``human_only``). Where the app was
    started being unknown is itself the answer: the ``NoLaunch`` given is
    returned.
    """
    if not commands_for(transition, specs):
        return NoCommand()
    match launch:
        case Launch():
            return PersonLine(hand_off(line, launch))
        case NoLaunch() as unplaced:
            return unplaced
        case unknown:
            assert_never(unknown)


def hand_off_for(
    actors: Iterable[ActorKind],
    line: CommandLine,
    specs: Mapping[str, CommandSpec],
    launch: Launched,
    transition: str,
) -> Who:
    """Who may take ``transition``, and for a person's step whether a line can be handed over."""
    kinds = frozenset(actors)
    if not human_only(kinds):
        return Open(kinds)
    return HumanOnly(hand_off_line(line, specs, launch, transition))


# What an app offers.

@dataclass(frozen=True)
class TransitionEntry:
    """A transition: its states, the command that takes it (``line``), all the commands
    tied to it (``taken_by``, in the order of their names) and who may."""

    name: str
    from_states: tuple[str, ...]  # empty: the transition creates a subject
    to_state: str
    line: CommandLine
    taken_by: tuple[str, ...]
    who: Who


@dataclass(frozen=True)
class ReadCommand:
    """A command that takes no transition and says it only reads (``for_ai(reads=True)``).

    The word is a promise by the command's author; nothing checks it.
    """

    name: str
    help: str
    line: CommandLine


@dataclass(frozen=True)
class OtherCommand:
    """A command of the app that takes no transition and does not say it only reads."""

    name: str
    help: str
    line: CommandLine


@dataclass(frozen=True)
class ActorRule:
    """How a caller names itself: the variable, and the two forms of its value."""

    env_var: str
    ai_form: str
    human_form: str


@dataclass(frozen=True)
class AppContract:
    """``others`` are the app's commands with no transition, by name, each a
    ``ReadCommand`` or an ``OtherCommand``; ``builtin_reads`` are the built-in
    commands that only read, by name."""

    package: str
    summary: str
    states: tuple[str, ...]
    transitions: tuple[TransitionEntry, ...]
    others: tuple[ReadCommand | OtherCommand, ...]
    builtin_reads: tuple[ReadCommand, ...]
    actor: ActorRule
    launch: Launched


@dataclass(frozen=True)
class NoSuchCommand:
    """Neither the app nor the built-ins that only read have a command of this name."""

    name: str


@dataclass(frozen=True)
class NotDeclaredReads:
    """The command exists but does not say it only reads."""

    name: str


@dataclass(frozen=True)
class NeedsArguments:
    """The command only reads, but it must be given arguments (``params``), and a hook gives none."""

    name: str
    params: tuple[str, ...]


NotReadable = NoSuchCommand | NotDeclaredReads | NeedsArguments


def read_command(contract: AppContract, name: str) -> ReadCommand | NotReadable:
    """The command of ``name`` that a hook may run: one that says it only reads and needs no arguments.

    This is the one place that decides it, and ``emit_request`` is its only
    caller. The app's commands are looked at first, then the built-ins that only
    read (an app may not take a built-in's name, so the two do not overlap).
    """
    for found in (*contract.others, *contract.builtin_reads):
        if found.name != name:
            continue
        match found:
            case OtherCommand():
                return NotDeclaredReads(name)
            case ReadCommand() as read:
                if read.line.words:  # the words hold only what must be given
                    return NeedsArguments(name, tuple(p.name for p in read.line.params if p.required))
                return read
            case unknown:
                assert_never(unknown)
    return NoSuchCommand(name)


def _commands_of(specs: Mapping[str, CommandSpec]) -> tuple[ReadCommand | OtherCommand, ...]:
    """The commands that take no transition, by name: the one place that says
    which of them only read, from the role discovery gave each."""
    found: list[ReadCommand | OtherCommand] = []
    for name in sorted(specs):
        spec = specs[name]
        line = _line_of(spec, None)
        match spec.role:
            case Reads():
                found.append(ReadCommand(spec.name, spec.help, line))
            case Marked() | Unmarked():
                found.append(OtherCommand(spec.name, spec.help, line))
            case TiedTo() | TiedToMissing():
                pass  # a transition's command is listed with its transition
            case unknown:
                assert_never(unknown)
    return tuple(found)


def _reads_of(specs: Mapping[str, CommandSpec]) -> tuple[ReadCommand, ...]:
    """The commands among ``specs`` that say they only read, by name."""
    return tuple(c for c in _commands_of(specs) if isinstance(c, ReadCommand))


def app_contract(
    package: str,
    summary: str,
    machine: Machine,
    specs: Mapping[str, CommandSpec],
    builtin_specs: Mapping[str, CommandSpec],
    launch: Launched,
) -> AppContract:
    """What the app offers, in work order. The only builder of an ``AppContract``.

    ``specs`` are the app's commands and ``builtin_specs`` the built-in ones.
    """
    states, ordered = work_order(machine)
    entries = []
    for transition in ordered:
        line = command_line(transition.name, None, specs)
        entries.append(TransitionEntry(
            transition.name,
            transition.from_states,
            transition.to_state,
            line,
            tuple(s.name for s in commands_for(transition.name, specs)),
            hand_off_for(transition.actors, line, specs, launch, transition.name),
        ))
    actor = ActorRule(
        ENV_VAR, actor_text(ActorKind.AI, "<agent name>"), actor_text(ActorKind.HUMAN, "<name>")
    )
    return AppContract(
        package, summary, states, tuple(entries), _commands_of(specs), _reads_of(builtin_specs),
        actor, launch,
    )
