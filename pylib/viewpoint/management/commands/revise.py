from dataclasses import asdict

from agentapp.management.base import BaseCommand, for_ai
from viewpoint import machine
from viewpoint.wire import Revision


@for_ai(transition=machine.REVISE, subject="viewpoint_id", keeps=machine.KEEPS[machine.REVISE])
class Command(BaseCommand):
    help = "Propose a new check for an active viewpoint; the current check stays in force until a human adopts it."

    def add_arguments(self, parser):
        parser.add_argument("viewpoint_id")
        parser.add_argument(f"--{machine.CHECK}", required=True)

    def handle(self, *args, **options):
        return asdict(Revision(options["viewpoint_id"], options[machine.CHECK]))
