from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="revise", subject="viewpoint_id", keeps=("check",))
class Command(BaseCommand):
    help = "Change the check of an active viewpoint; it must be adopted again."

    def add_arguments(self, parser):
        parser.add_argument("viewpoint_id")
        parser.add_argument("--check", required=True)

    def handle(self, *args, **options):
        return {"viewpoint": options["viewpoint_id"], "check": options["check"]}
