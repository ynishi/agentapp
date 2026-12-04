from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="propose", subject="plan_id")
class Command(BaseCommand):
    help = "Put a draft plan up for approval."

    def add_arguments(self, parser):
        parser.add_argument("plan_id")

    def handle(self, *args, **options):
        return {"plan": options["plan_id"]}
