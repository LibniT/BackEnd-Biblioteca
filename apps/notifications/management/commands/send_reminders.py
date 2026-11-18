"""Remind users of their approved services 3 days and 1 day before (decision 4, F9).

Space reservations, advisories and trainings; tablets are booked with little notice and
get none. Meant to run every hour (cron or Celery beat); see the README.
"""

import datetime

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType, ServiceRequest
from apps.core.requests import DETAIL_RELATIONS, summarize
from apps.notifications.models import EventType, Notification
from apps.notifications.services import notify

# Hours before the start when each reminder goes out, from the closest to the furthest.
WINDOWS = (24, 72)


def _window(hours_left: float) -> int | None:
    """The reminder window a service starting in `hours_left` hours is in."""
    return next((hours for hours in WINDOWS if 0 <= hours_left <= hours), None)


class Command(BaseCommand):
    help = "Envía los recordatorios de los servicios aprobados 3 días y 1 día antes."

    def handle(self, *args, **options):
        now = timezone.localtime()
        dates = (now.date(), (now + datetime.timedelta(hours=max(WINDOWS))).date())
        # shortcut: two runs at the same time could both remind; run it from a single
        # scheduler (one cron entry or one beat process).
        requests = ServiceRequest.objects.filter(
            Q(space_reservation__date__range=dates)
            | Q(advisory__scheduled_date__range=dates)
            | Q(training__desired_date__range=dates),
            status=RequestStatus.APPROVED,
            request_type__in=(
                RequestType.SPACE_RESERVATION,
                RequestType.ADVISORY,
                RequestType.TRAINING,
            ),
        ).select_related("requester", *DETAIL_RELATIONS)
        reminded = 0
        for service_request in requests:
            summary = summarize(service_request)
            start = summary.scheduled_for
            hours = _window((start - now).total_seconds() / 3600) if start else None
            if hours is None:
                continue
            # Each window reminds once: a reminder sent inside it (or closer) counts.
            already = Notification.objects.filter(
                service_request=service_request,
                event_type=EventType.REMINDER,
                created_at__gte=start - datetime.timedelta(hours=hours),
            )
            if already.exists():
                continue
            notify(
                EventType.REMINDER,
                service_request.requester,
                _context(service_request, summary.title, timezone.localtime(start)),
                service_request,
            )
            reminded += 1
        self.stdout.write(f"Recordatorios procesados: {reminded}")


def _context(service_request: ServiceRequest, title: str, start: datetime.datetime) -> dict:
    context = {
        "title": title,
        "date": start.strftime("%d/%m/%Y"),
        "start_time": start.strftime("%H:%M"),
    }
    if service_request.request_type == RequestType.SPACE_RESERVATION:
        reservation = service_request.space_reservation
        context |= {
            "space": reservation.space.name,
            "end_time": reservation.end_time.strftime("%H:%M"),
        }
    return context
