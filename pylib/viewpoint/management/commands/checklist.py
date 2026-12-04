from dataclasses import asdict, dataclass

from agentapp.management.base import BaseCommand, for_ai
from viewpoint.views import Unreadable, in_force, viewpoints


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    check: str


@dataclass(frozen=True)
class Checklist:
    checks: list[Check]
    unreadable: list[str]


@for_ai
class Command(BaseCommand):
    help = (
        "Print a Markdown checklist of the viewpoints in force, to paste into a review. "
        "Viewpoints that cannot be read are left out and their ids listed."
    )

    def handle(self, *args, **options):
        read = viewpoints(self.ai.subjects.values())
        checks = [Check(v.id, v.title, v.check) for v in in_force(read)]
        skipped = [v.id for v in read if isinstance(v, Unreadable)]
        for item in checks:
            self.stdout.write(f"- [ ] {item.title}: {item.check}")
        if skipped:
            self.stdout.write(f"unreadable, left out: {', '.join(skipped)}")
        return asdict(Checklist(checks, skipped))
