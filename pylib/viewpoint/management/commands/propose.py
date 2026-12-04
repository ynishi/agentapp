from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="propose", keeps=("title", "check"))
class Command(BaseCommand):
    help = "Propose a review viewpoint (it is not in force until a human adopts it)."

    def add_arguments(self, parser):
        parser.add_argument("title")
        parser.add_argument("--check", required=True)

    def handle(self, *args, **options):
        made = sum(
            1 for r in self.ai.records
            if r.transition is not None and r.transition.transition == "propose"
        )
        return {
            "subject": f"V-{made + 1}",
            "title": options["title"],
            "check": options["check"],
        }
