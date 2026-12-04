from agentapp.management.base import BaseCommand, for_ai
from viewpoint import machine


@for_ai(transition=machine.PROPOSE, keeps=("title", "check"))
class Command(BaseCommand):
    help = "Propose a review viewpoint (it is not in force until a human adopts it)."

    def add_arguments(self, parser):
        parser.add_argument("title")
        parser.add_argument("--check", required=True)

    def handle(self, *args, **options):
        return {
            "subject": self.ai.next_id("V"),
            "title": options["title"],
            "check": options["check"],
        }
