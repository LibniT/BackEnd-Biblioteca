"""Mark overdue tablet loans and alert the user and the loans staff (RF-24 / HU-24).

Meant to run every 15 minutes or every hour (cron or Celery beat), like
send_reminders; see the README.
"""

from django.core.management.base import BaseCommand

from apps.tablets.services import check_overdue_loans


class Command(BaseCommand):
    help = "Marca como vencidos los préstamos de tablet no devueltos a tiempo y avisa."

    def handle(self, *args, **options):
        self.stdout.write(f"Préstamos vencidos: {check_overdue_loans()}")
