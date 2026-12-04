from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="start", subject="plan_id")
class Command(BaseCommand):
    help = "Start work on an approved plan."

    def add_arguments(self, parser):
        parser.add_argument("plan_id")

    def handle(self, *args, **options):
        return {"plan": options["plan_id"]}
