from dataclasses import asdict

from agentapp.management.base import BaseCommand, for_ai
from plan import machine
from plan.wire import Decision


@for_ai(transition=machine.APPROVE, subject="plan_id")
class Command(BaseCommand):
    help = "Approve a proposed plan (a human decides)."

    def add_arguments(self, parser):
        parser.add_argument("plan_id")
        parser.add_argument("--reason", required=True)

    def handle(self, *args, **options):
        return asdict(Decision(options["plan_id"], options["reason"]))
