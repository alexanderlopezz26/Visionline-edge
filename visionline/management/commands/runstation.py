from time import sleep

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError

from visionline import station


class Command(BaseCommand):
    help = "Advance replay and controller deliveries from a foreground process."
    requires_migrations_checks = True

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Check one station tick and exit.")

    def handle(self, *args, **options):
        try:
            if options["once"]:
                row = station.command("tick", worker=True)
                self.stdout.write(f"{row.state} {row.position}/{len(row.files)}")
                return

            self.stdout.write("Station clock running. Press Ctrl+C to stop.")
            self.stdout.flush()
            while True:
                station.command("tick", worker=True)
                sleep(station.WORKER_INTERVAL.total_seconds())
        except KeyboardInterrupt:
            self.stdout.write("Station clock stopped.")
        except OperationalError:
            raise CommandError("Station database unavailable. Start PostgreSQL and rerun runstation.") from None
