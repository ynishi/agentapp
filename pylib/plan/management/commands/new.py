from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="new", keeps=("title",))
class Command(BaseCommand):
    help = "Create a plan in draft."

    def add_arguments(self, parser):
        parser.add_argument("title")

    def handle(self, *args, **options):
        return {"subject": self.ai.next_id("P"), "title": options["title"]}
