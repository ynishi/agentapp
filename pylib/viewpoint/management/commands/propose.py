from dataclasses import asdict

from agentapp.management.base import BaseCommand, for_ai
from viewpoint import machine
from viewpoint.wire import NewViewpoint


@for_ai(transition=machine.PROPOSE, keeps=machine.KEEPS[machine.PROPOSE])
class Command(BaseCommand):
    help = "Propose a review viewpoint (it is not in force until a human adopts it)."

    def add_arguments(self, parser):
        parser.add_argument(machine.TITLE)
        parser.add_argument(f"--{machine.CHECK}", required=True)

    def handle(self, *args, **options):
        return asdict(
            NewViewpoint(self.ai.next_id("V"), options[machine.TITLE], options[machine.CHECK])
        )
