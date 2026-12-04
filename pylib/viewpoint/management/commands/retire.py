from agentapp.management.base import BaseCommand, for_ai
from viewpoint import machine


@for_ai(transition=machine.RETIRE, subject="viewpoint_id")
class Command(BaseCommand):
    help = "Take an active or revising viewpoint out of force (a human decides)."

    def add_arguments(self, parser):
        parser.add_argument("viewpoint_id")
        parser.add_argument("--reason", required=True)

    def handle(self, *args, **options):
        return {"viewpoint": options["viewpoint_id"]}
