from dataclasses import asdict, dataclass, fields

from agentapp.management.base import BaseCommand, for_ai
from viewpoint.views import Unreadable, viewpoints


@dataclass(frozen=True)
class Match:
    id: str
    title: str
    state: str


@dataclass(frozen=True)
class SearchResult:
    viewpoints: list[Match]
    unreadable: list[str]


@for_ai
class Command(BaseCommand):
    help = (
        "Find the viewpoints whose title or check contains the text (any case). "
        "Viewpoints that cannot be read are not searched and their ids listed."
    )

    def add_arguments(self, parser):
        parser.add_argument("text")

    def handle(self, *args, **options):
        needle = options["text"].casefold()
        found: list[Match] = []
        skipped: list[str] = []
        for v in viewpoints(self.ai.subjects.values()):
            if isinstance(v, Unreadable):
                skipped.append(v.id)  # it has no title or check to match
                continue
            # Everything the variant was given but its id: the title and each
            # check it has (its state is a tag, not something it says).
            says = [getattr(v, f.name) for f in fields(v) if f.init and f.name != "id"]
            if any(needle in text.casefold() for text in says):
                found.append(Match(v.id, v.title, v.state))
        for m in found:
            self.stdout.write(f"{m.id}\t{m.title}\t{m.state}")
        if skipped:
            self.stdout.write(f"unreadable, not searched: {', '.join(skipped)}")
        return asdict(SearchResult(found, skipped))
