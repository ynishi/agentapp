from dataclasses import asdict

from agentapp.management.base import BaseCommand, for_ai
from plan import machine
from plan.wire import PlanRef


@for_ai(transition=machine.START, subject="plan_id")
class Command(BaseCommand):
    help = "Start work on an approved plan."

    def add_arguments(self, parser):
        parser.add_argument("plan_id")

    def handle(self, *args, **options):
        return asdict(PlanRef(options["plan_id"]))
