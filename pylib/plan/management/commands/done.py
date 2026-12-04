from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="done", subject="plan_id")
class Command(BaseCommand):
    help = "Finish a plan that is being worked on."

    def add_arguments(self, parser):
        parser.add_argument("plan_id")

    def handle(self, *args, **options):
        return {"plan": options["plan_id"]}
