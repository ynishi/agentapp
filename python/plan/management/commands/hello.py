from agentapp.management.base import BaseCommand


class Command(BaseCommand):
    help = "Say hello."

    def add_arguments(self, parser):
        parser.add_argument("who", nargs="?", default="world")

    def handle(self, *args, **options):
        self.stdout.write("hello %s" % options["who"])
