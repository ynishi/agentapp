from dataclasses import asdict, dataclass

from agentapp.management.base import BaseCommand, for_ai
from viewpoint.machine import MACHINE
from viewpoint.views import Unreadable, state_of, viewpoints


@dataclass(frozen=True)
class Row:
    id: str
    title: str
    state: str


@dataclass(frozen=True)
class UnreadableRow:
    id: str
    state: str
    why: str
    fix: str
    unreadable: bool = True


@dataclass(frozen=True)
class Listing:
    viewpoints: list[Row | UnreadableRow]


@for_ai
class Command(BaseCommand):
    help = "List the viewpoints with their id, title and state."

    def add_arguments(self, parser):
        parser.add_argument(
            "--state", choices=MACHINE.states, help="Only viewpoints in this state."
        )

    def handle(self, *args, **options):
        wanted = options["state"]
        found: list[Row | UnreadableRow] = []
        for v in viewpoints(self.ai.subjects.values()):
            if isinstance(v, Unreadable):
                found.append(UnreadableRow(v.id, v.state, v.why, v.fix))
            else:
                found.append(Row(v.id, v.title, state_of(v)))
        if wanted is not None:
            found = [v for v in found if v.state == wanted]
        for v in found:
            title = "(unreadable)" if isinstance(v, UnreadableRow) else v.title
            self.stdout.write(f"{v.id}\t{title}\t{v.state}")
        return asdict(Listing(found))
