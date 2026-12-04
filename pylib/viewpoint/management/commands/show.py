from agentapp.management.base import BaseCommand, CommandError, for_ai
from viewpoint.views import Unreadable, as_data, viewpoints


@for_ai
class Command(BaseCommand):
    help = "Show one viewpoint: its title, state, the check in force and any check proposed."

    def add_arguments(self, parser):
        parser.add_argument("viewpoint_id")

    def handle(self, *args, **options):
        wanted = options["viewpoint_id"]
        matching = viewpoints(s for s in self.ai.subjects.values() if s.id == wanted)
        if not matching:
            raise CommandError(f"no viewpoint named {wanted!r}")
        (found,) = matching
        if isinstance(found, Unreadable):
            raise CommandError(f"{found.id} cannot be read: {found.why}. {found.fix}.")
        data = as_data(found)
        for name, value in data.items():
            self.stdout.write(f"{name}: {value}")
        return data
