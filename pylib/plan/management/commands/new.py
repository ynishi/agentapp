from dataclasses import asdict

from agentapp.management.base import BaseCommand, for_ai
from plan import machine
from plan.wire import Created


@for_ai(transition=machine.NEW, keeps=("title",))
class Command(BaseCommand):
    help = "Create a plan in draft."

    def add_arguments(self, parser):
        parser.add_argument("title")

    def handle(self, *args, **options):
        return asdict(Created(self.ai.next_id("P"), options["title"]))
