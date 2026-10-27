"""Read-only queries of the advisories module."""

import datetime

from django.db.models import Count, F, Min, Q, QuerySet
from django.utils import timezone

from apps.core.models import RequestStatus

from .models import AdvisoryAppointment, AdvisorySlot, AdvisoryTopic, SlotStatus

BOOKED = RequestStatus.APPROVED


def _offered_slots() -> QuerySet[AdvisorySlot]:
    """Future slots of active schedules and topics that still have a free place."""
    now = timezone.localtime()
    return (
        AdvisorySlot.objects.filter(
            status=SlotStatus.AVAILABLE,
            schedule__is_active=True,
            schedule__topic__is_active=True,
        )
        .filter(Q(date__gt=now.date()) | Q(date=now.date(), start_time__gt=now.time()))
        .annotate(
            booked=Count("appointments", filter=Q(appointments__service_request__status=BOOKED))
        )
        .annotate(free=F("capacity") - F("booked"))
        .filter(free__gt=0)
    )


def available_slots(
    topic: AdvisoryTopic, start: datetime.date, end: datetime.date
) -> QuerySet[AdvisorySlot]:
    """Slots of `topic` between two dates a user can book (HU-14)."""
    return (
        _offered_slots()
        .filter(schedule__topic=topic, date__range=(start, end))
        .select_related("schedule__facilitator")
        .order_by("date", "start_time")
    )


def next_available_date(topic: AdvisoryTopic, after: datetime.date) -> datetime.date | None:
    """First date after `after` with a bookable slot of `topic` (HU-14, CA4)."""
    return (
        _offered_slots()
        .filter(schedule__topic=topic, date__gt=after)
        .aggregate(first=Min("date"))["first"]
    )


def topics_with_places(exclude: AdvisoryTopic) -> list[dict]:
    """Other active topics with a bookable slot and their first date (HU-14, CA4)."""
    rows = (
        _offered_slots()
        .exclude(schedule__topic=exclude)
        .values("schedule__topic_id", "schedule__topic__name")
        .annotate(next_date=Min("date"))
        .order_by("next_date", "schedule__topic__name")
    )
    return [
        {
            "id": row["schedule__topic_id"],
            "name": row["schedule__topic__name"],
            "next_date": row["next_date"],
        }
        for row in rows
    ]


def facilitator_agenda(
    facilitator, start: datetime.date, end: datetime.date
) -> QuerySet[AdvisoryAppointment]:
    """Booked or recorded appointments of the facilitator's slots in a range (HU-15)."""
    return (
        AdvisoryAppointment.objects.filter(
            slot__schedule__facilitator=facilitator,
            slot__date__range=(start, end),
            service_request__status__in=(BOOKED, RequestStatus.COMPLETED),
        )
        .select_related("slot__schedule__topic", "service_request__requester")
        .order_by("slot__date", "slot__start_time", "pk")
    )
