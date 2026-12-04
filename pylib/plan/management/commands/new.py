from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="new", keeps=("title",))
class Command(BaseCommand):
    help = "Create a plan in draft."

    def add_arguments(self, parser):
        parser.add_argument("title")

    def handle(self, *args, **options):
        made = sum(
            1 for r in self.ai.records
            if r.transition is not None and r.transition.transition == "new"
        )
        return {"subject": f"P-{made + 1}", "title": options["title"]}
