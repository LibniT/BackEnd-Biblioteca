"""Mark overdue tablet loans and alert the user and the loans staff (RF-24 / HU-24).

Meant to run every 15 minutes or every hour (cron or Celery beat), like
send_reminders; see the README.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.tablets.services import check_overdue_loans


class Command(BaseCommand):
    help = "Marca como vencidos los préstamos de tablet no devueltos a tiempo y avisa."

    def handle(self, *args, **options):
        marked, failed = check_overdue_loans()
        self.stdout.write(f"Préstamos vencidos: {marked}")
        if failed:
            # Non-zero exit, so cron or Celery report it; details are in the log.
            raise CommandError(f"{failed} préstamo(s) no se pudieron marcar; revisa el log.")
