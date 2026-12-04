from dataclasses import asdict, dataclass

from agentapp.management.base import BaseCommand, for_ai
from viewpoint.machine import MACHINE
from viewpoint.views import Unreadable, state_of, viewpoints


@dataclass(frozen=True)
class Stats:
    counts: dict[str, int]
    total: int
    unreadable: int


@for_ai
class Command(BaseCommand):
    help = "Show how many viewpoints are in each state, the total and how many cannot be read."

    def handle(self, *args, **options):
        counts = dict.fromkeys(MACHINE.states, 0)
        unreadable = 0
        for v in viewpoints(self.ai.subjects.values()):
            state = state_of(v)
            counts[state] = counts.get(state, 0) + 1  # an unreadable one may have an unknown state
            if isinstance(v, Unreadable):
                unreadable += 1
        stats = Stats(counts, sum(counts.values()), unreadable)
        for state, n in stats.counts.items():
            self.stdout.write(f"{state}: {n}")
        self.stdout.write(f"total: {stats.total}")
        self.stdout.write(f"unreadable: {stats.unreadable}")
        return asdict(stats)
