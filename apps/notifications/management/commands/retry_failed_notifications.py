"""Try again the e-mails that failed in the last 24 hours (RF-27 / HU-27).

send_notification() already tries 3 times in a row; if the SMTP server was down for a
while, this command gives each failed e-mail one more try per run. Older failures
are left alone: the notice is no longer timely. Meant to run every 15 minutes or
every hour, from a single scheduler.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.notifications.models import Notification, NotificationStatus
from apps.notifications.services import send_notification

WINDOW = timedelta(hours=24)


class Command(BaseCommand):
    help = "Reintenta una vez los correos que fallaron en las últimas 24 horas."

    def handle(self, *args, **options):
        failed = Notification.objects.filter(
            status=NotificationStatus.FAILED, created_at__gte=timezone.now() - WINDOW
        ).order_by("created_at", "pk")
        sent = 0
        total = 0
        for notification in failed:
            send_notification(notification, tries=1)
            total += 1
            sent += notification.status == NotificationStatus.SENT
        self.stdout.write(f"Correos reintentados: {total}; enviados: {sent}")
