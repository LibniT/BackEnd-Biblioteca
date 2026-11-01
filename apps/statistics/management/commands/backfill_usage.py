"""Create the usage records of requests made before HU-25 (RF-25).

Run it once after deploying Iteration 4; running it again creates nothing.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.statistics.services import backfill_usage


class Command(BaseCommand):
    help = "Crea los registros estadísticos que faltan de las solicitudes existentes."

    def handle(self, *args, **options):
        created, failed = backfill_usage()
        self.stdout.write(f"Registros estadísticos creados: {created}")
        if failed:
            # Non-zero exit so whoever runs it notices; details are in the log.
            raise CommandError(f"{failed} solicitud(es) no se pudieron registrar; revisa el log.")
