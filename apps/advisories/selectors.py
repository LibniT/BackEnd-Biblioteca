"""Read-only queries of the advisories module."""

import datetime

from django.db.models import Prefetch, Q, QuerySet

from apps.core.models import RequestStatus, ServiceRequestHistory

from .models import AdvisoryAppointment


def appointments() -> QuerySet[AdvisoryAppointment]:
    return AdvisoryAppointment.objects.select_related(
        "service_request__requester", "topic", "facilitator"
    )


def with_history(queryset: QuerySet[AdvisoryAppointment]) -> QuerySet[AdvisoryAppointment]:
    return queryset.prefetch_related(
        Prefetch(
            "service_request__history",
            ServiceRequestHistory.objects.select_related("changed_by"),
        )
    )


def inbox(filters: dict) -> QuerySet[AdvisoryAppointment]:
    """The librarian's inbox, newest first. `from` and `to` filter by the request's date
    (the assigned one, or the desired one while pending) and include both days."""
    rows = appointments()
    if filters.get("status"):
        rows = rows.filter(service_request__status=filters["status"])
    if filters.get("topic"):
        rows = rows.filter(topic_id=filters["topic"])
    if filters.get("from"):
        rows = rows.filter(
            Q(scheduled_date__gte=filters["from"])
            | Q(scheduled_date__isnull=True, desired_date__gte=filters["from"])
        )
    if filters.get("to"):
        rows = rows.filter(
            Q(scheduled_date__lte=filters["to"])
            | Q(scheduled_date__isnull=True, desired_date__lte=filters["to"])
        )
    term = (filters.get("search") or "").strip()
    if term:
        person = "service_request__requester__"
        rows = rows.filter(
            Q(**{f"{person}first_name__icontains": term})
            | Q(**{f"{person}last_name__icontains": term})
            | Q(**{f"{person}email__icontains": term})
            | Q(topic__name__icontains=term)
        )
    return rows.order_by("-service_request__created_at", "-pk")


def facilitator_agenda(
    facilitator, start: datetime.date, end: datetime.date
) -> QuerySet[AdvisoryAppointment]:
    """Approved or recorded appointments the facilitator attends in a range (HU-15)."""
    return (
        appointments()
        .filter(
            facilitator=facilitator,
            scheduled_date__range=(start, end),
            service_request__status__in=(RequestStatus.APPROVED, RequestStatus.COMPLETED),
        )
        .order_by("scheduled_date", "start_time", "pk")
    )
