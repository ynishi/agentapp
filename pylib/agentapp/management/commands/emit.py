"""emit: the app's contract written for an agent: a skill, an AGENTS.md section or a hook.

It writes no file. The rendered text and the name to save it under are in the
envelope's ``data`` (``target``, ``filename``, ``content``, ``notes``), and the
``text`` says where to put it. For a hook, ``settings`` is the entry of
``settings.json`` that runs it (``null`` for the skill and the section).

``--event``, ``--run``, ``--matcher`` and ``--max-chars`` choose a hook: with no
``--event`` it is the ``PreToolUse`` guard; with ``SessionStart`` or
``UserPromptSubmit`` it runs the read command named by ``--run`` and adds its
text to the context. Which options may go together is decided by
``emit_request``, not here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, assert_never

from agentapp.domain.actor import Actor
from agentapp.domain.outcome import Done, FailedRun
from agentapp.domain.plain import plain
from agentapp.domain.record import Record
from agentapp.management.base import BaseCommand, CommandParser
from agentapp.management.builtin import BuiltinContext, Plan
from agentapp.management.contract import app_contract
from agentapp.management.emit import (
    DEFAULT_MAX_CHARS,
    EVENTS,
    GUARD_MATCHER,
    HookEventName,
    TARGETS,
    AgentsRequest,
    BadSessionMatcher,
    CannotRun,
    Context,
    ContextNeedsRun,
    Guard,
    GuardTakesNoOptions,
    HookOptionWithoutHook,
    MaxCharsTooSmall,
    NoLaunchForContext,
    NoSettings,
    NotAChoice,
    PromptTakesNoMatcher,
    Rendered,
    SessionSource,
    SettingsFragment,
    SkillRequest,
    emit_request,
    problem_info,
    render_agents,
    render_hook,
    render_skill,
)


# The wire of ``settings``: the shape of the ``hooks`` entry of ``settings.json``.
# An entry with no matcher has no ``matcher`` key, so it is a form of its own.

@dataclass(frozen=True)
class CommandHookWire:
    command: str
    timeout: int
    type: str = field(default="command", init=False)


@dataclass(frozen=True)
class MatchedGroupWire:
    matcher: str
    hooks: tuple[CommandHookWire, ...]


@dataclass(frozen=True)
class GroupWire:
    hooks: tuple[CommandHookWire, ...]


@dataclass(frozen=True)
class SettingsWire:
    hooks: dict[str, tuple[MatchedGroupWire | GroupWire, ...]]


def _settings_wire(settings: SettingsFragment | NoSettings) -> SettingsWire | None:
    """The one place a settings fragment becomes its wire; no fragment is null."""
    match settings:
        case NoSettings():
            return None
        case SettingsFragment(event=event, matcher=None, command=command, timeout=timeout):
            return SettingsWire({event: (GroupWire((CommandHookWire(command, timeout),)),)})
        case SettingsFragment(
            event=event, matcher=str() as matcher, command=command, timeout=timeout
        ):
            matched = MatchedGroupWire(matcher, (CommandHookWire(command, timeout),))
            return SettingsWire({event: (matched,)})
        case unknown:
            assert_never(unknown)


@dataclass(frozen=True)
class Emitted:
    """What the envelope's ``data`` holds: the target, and what was rendered for it."""

    target: str
    filename: str
    content: str
    notes: str
    settings: SettingsWire | None


_CONTEXT_EVENTS = (
    f"{HookEventName.SESSION_START.value} and {HookEventName.USER_PROMPT_SUBMIT.value}"
)


class Command(BaseCommand):
    help = "Write what the app offers for an agent: a skill, an AGENTS.md section or a hook."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("target", choices=TARGETS, help="What to emit.")
        parser.add_argument(
            "--event", choices=EVENTS, default=None,
            help=f"For a hook: the event. {HookEventName.PRE_TOOL_USE.value} (the default) "
            f"checks {GUARD_MATCHER} commands; {HookEventName.SESSION_START.value} and "
            f"{HookEventName.USER_PROMPT_SUBMIT.value} add the text of a read command to the context.",
        )
        parser.add_argument(
            "--run", default=None,
            help=f"For {_CONTEXT_EVENTS}: the read command to run, "
            "one that only reads and takes no arguments.",
        )
        parser.add_argument(
            "--matcher", default=None,
            help=f"For {HookEventName.SESSION_START.value}: the sources to run on "
            f"({', '.join(s.value for s in SessionSource)}), joined by |. "
            "The default is every source.",
        )
        parser.add_argument(
            "--max-chars", type=int, default=None,
            help=f"For {_CONTEXT_EVENTS}: the most characters of the text to "
            f"add (the default is {DEFAULT_MAX_CHARS}).",
        )

    def plan(self, ctx: BuiltinContext, parsed: dict[str, Any]) -> Plan:
        def execute(actor: Actor, records: tuple[Record, ...]) -> Done | FailedRun:
            contract = app_contract(
                ctx.package, ctx.summary, ctx.machine, ctx.specs, ctx.builtin_specs, ctx.launch
            )
            request = emit_request(
                contract, parsed["target"], parsed.get("event"), parsed.get("run"),
                parsed.get("matcher"), parsed.get("max_chars"),
            )
            rendered: Rendered
            match request:
                case SkillRequest():
                    rendered = render_skill(contract)
                case AgentsRequest():
                    rendered = render_agents(contract)
                case Guard() | Context() as hook:
                    rendered = render_hook(contract, hook)
                case (
                    HookOptionWithoutHook() | GuardTakesNoOptions() | ContextNeedsRun()
                    | CannotRun() | NoLaunchForContext() | PromptTakesNoMatcher()
                    | BadSessionMatcher() | MaxCharsTooSmall() | NotAChoice()
                ) as problem:
                    return FailedRun(problem_info(problem))
                case unknown:
                    assert_never(unknown)
            emitted = Emitted(
                parsed["target"], rendered.filename, rendered.content, rendered.notes,
                _settings_wire(rendered.settings),
            )
            return Done(rendered.notes, plain(emitted))

        return Plan(execute)
