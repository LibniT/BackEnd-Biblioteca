"""Create the usage records of requests made before HU-25 (RF-25).

Run it once after deploying Iteration 4; running it again creates nothing. After
deploying 2.1.0 run it with --refresh once, to fill campus, topic, times and rating
in the existing records.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.statistics.services import backfill_usage


class Command(BaseCommand):
    help = "Crea los registros estadísticos que faltan de las solicitudes existentes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--refresh",
            action="store_true",
            help="Recalcula también los datos del servicio de los registros existentes.",
        )

    def handle(self, *args, **options):
        created, failed = backfill_usage(refresh=options["refresh"])
        verb = "guardados" if options["refresh"] else "creados"
        self.stdout.write(f"Registros estadísticos {verb}: {created}")
        if failed:
            # Non-zero exit so whoever runs it notices; details are in the log.
            raise CommandError(f"{failed} solicitud(es) no se pudieron registrar; revisa el log.")
