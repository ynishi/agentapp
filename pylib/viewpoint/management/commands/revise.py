from agentapp.management.base import BaseCommand, for_ai
from viewpoint import machine


@for_ai(transition=machine.REVISE, subject="viewpoint_id", keeps=("check",))
class Command(BaseCommand):
    help = "Propose a new check for an active viewpoint; the current check stays in force until a human adopts it."

    def add_arguments(self, parser):
        parser.add_argument("viewpoint_id")
        parser.add_argument("--check", required=True)

    def handle(self, *args, **options):
        return {"viewpoint": options["viewpoint_id"], "check": options["check"]}
