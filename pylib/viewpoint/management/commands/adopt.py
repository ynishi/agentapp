from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="adopt", subject="viewpoint_id")
class Command(BaseCommand):
    help = "Put a proposed viewpoint in force (a human decides)."

    def add_arguments(self, parser):
        parser.add_argument("viewpoint_id")
        parser.add_argument("--reason", required=True)

    def handle(self, *args, **options):
        return {"viewpoint": options["viewpoint_id"]}
