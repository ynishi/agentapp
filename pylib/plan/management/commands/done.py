from dataclasses import asdict

from agentapp.management.base import BaseCommand, for_ai
from plan.wire import PlanRef


@for_ai(transition="done", subject="plan_id")
class Command(BaseCommand):
    help = "Finish a plan that is being worked on."

    def add_arguments(self, parser):
        parser.add_argument("plan_id")

    def handle(self, *args, **options):
        return asdict(PlanRef(options["plan_id"]))
