from agentapp.management.base import BaseCommand, for_ai


@for_ai(transition="reject", subject="plan_id")
class Command(BaseCommand):
    help = "Send a proposed plan back to draft (a human decides)."

    def add_arguments(self, parser):
        parser.add_argument("plan_id")
        parser.add_argument("--reason", required=True)

    def handle(self, *args, **options):
        return {"plan": options["plan_id"], "reason": options["reason"]}
