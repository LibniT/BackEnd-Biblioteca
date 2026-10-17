"""Remind users of their approved space reservations (RF-27 / HU-27, CA2).

Meant to run every hour (cron or Celery beat); see the README.
"""

from datetime import datetime, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.spaces.models import SpaceReservation

WINDOW = timedelta(hours=24)


class Command(BaseCommand):
    help = "Envía el recordatorio de las reservas aprobadas que empiezan en las próximas 24 horas."

    def handle(self, *args, **options):
        now = timezone.localtime()
        until = now + WINDOW
        # shortcut: two runs at the same time could both remind; run it from a single
        # scheduler (one cron entry or one beat process).
        reservations = (
            SpaceReservation.objects.filter(
                service_request__request_type=RequestType.SPACE_RESERVATION,
                service_request__status=RequestStatus.APPROVED,
                date__range=(now.date(), until.date()),
            )
            # The reminder Notification is what marks a reservation as already reminded.
            .exclude(service_request__notifications__event_type=EventType.REMINDER)
            .select_related("space", "service_request__requester")
        )
        reminded = 0
        for reservation in reservations:
            start = timezone.make_aware(datetime.combine(reservation.date, reservation.start_time))
            if not now <= start <= until:
                continue
            notify(
                EventType.REMINDER,
                reservation.service_request.requester,
                {
                    "space": reservation.space.name,
                    "date": reservation.date.strftime("%d/%m/%Y"),
                    "start_time": reservation.start_time.strftime("%H:%M"),
                    "end_time": reservation.end_time.strftime("%H:%M"),
                },
                reservation.service_request,
            )
            reminded += 1
        self.stdout.write(f"Recordatorios procesados: {reminded}")
