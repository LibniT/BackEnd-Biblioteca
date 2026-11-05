"""Read-only queries of the spaces module."""

import datetime

from django.db.models import Prefetch, Q, QuerySet

from apps.core.models import RequestType, ServiceRequestHistory

from .availability import ACTIVE_REQUEST_STATUSES
from .models import Space, SpaceBlock, SpaceReservation, SpaceSchedule, SpaceStatus

SCHEDULE_ORDERING = ("day_of_week", "start_time")


def active_spaces() -> QuerySet[Space]:
    """Spaces open for reservations, each with its active opening hours (HU-17)."""
    schedules = SpaceSchedule.objects.filter(is_active=True).order_by(*SCHEDULE_ORDERING)
    return (
        Space.objects.filter(status=SpaceStatus.ACTIVE)
        .order_by("name")
        .prefetch_related(Prefetch("schedules", queryset=schedules, to_attr="active_schedules"))
    )


def all_spaces() -> QuerySet[Space]:
    """Every space in any status, with all its opening hours, for the administration."""
    return Space.objects.order_by("name").prefetch_related(
        Prefetch("schedules", queryset=SpaceSchedule.objects.order_by(*SCHEDULE_ORDERING))
    )


# --- Reservation management (HU-19) ----------------------------------------------------


def _space_reservations() -> QuerySet[SpaceReservation]:
    return SpaceReservation.objects.filter(
        service_request__request_type=RequestType.SPACE_RESERVATION
    ).select_related("space", "service_request", "service_request__requester")


def reservation_inbox(filters: dict | None = None) -> QuerySet[SpaceReservation]:
    """Every space reservation, newest request first, for the staff inbox (HU-19).

    `filters` may hold: status, space (id or Space), date_from, date_to and search
    (requester's e-mail, names or institutional id).
    """
    filters = filters or {}
    reservations = _space_reservations().order_by("-service_request__created_at", "-pk")
    if filters.get("status"):
        reservations = reservations.filter(service_request__status=filters["status"])
    if filters.get("space"):
        reservations = reservations.filter(space=filters["space"])
    if filters.get("date_from"):
        reservations = reservations.filter(date__gte=filters["date_from"])
    if filters.get("date_to"):
        reservations = reservations.filter(date__lte=filters["date_to"])
    term = (filters.get("search") or "").strip()
    if term:
        reservations = reservations.filter(
            Q(service_request__requester__email__icontains=term)
            | Q(service_request__requester__first_name__icontains=term)
            | Q(service_request__requester__last_name__icontains=term)
            | Q(service_request__requester__institutional_id__icontains=term)
        )
    return reservations


def reservation_detail() -> QuerySet[SpaceReservation]:
    """Space reservations with who registered them and their status history (HU-19)."""
    history = ServiceRequestHistory.objects.select_related("changed_by").order_by(
        "created_at", "pk"
    )
    return (
        _space_reservations()
        .select_related("service_request__created_by")
        .prefetch_related(Prefetch("service_request__history", queryset=history))
    )


# --- Blocks (HU-20) --------------------------------------------------------------------


def affected_reservations(
    space: Space,
    start_date: datetime.date,
    end_date: datetime.date,
    start_time: datetime.time | None = None,
    end_time: datetime.time | None = None,
) -> QuerySet[SpaceReservation]:
    """Reservations of `space` that a block would take away (HU-20).

    Only reservations still holding their time (ACTIVE_REQUEST_STATUSES) on a date of
    the range. Without hours the block covers whole days; with hours, only the
    reservations that overlap them. Ordered by date and time.
    """
    reservations = SpaceReservation.objects.filter(
        space=space,
        date__range=(start_date, end_date),
        service_request__status__in=ACTIVE_REQUEST_STATUSES,
    )
    if start_time is not None and end_time is not None:
        reservations = reservations.filter(start_time__lt=end_time, end_time__gt=start_time)
    return reservations.select_related(
        "space", "service_request", "service_request__requester"
    ).order_by("date", "start_time", "pk")


def current_blocks(filters: dict | None = None) -> QuerySet[SpaceBlock]:
    """Blocks not cancelled, the latest start first (HU-20).

    `filters` may hold: space (id), date_from and date_to; a block is listed when any
    of its days falls in that range.
    """
    filters = filters or {}
    blocks = (
        SpaceBlock.objects.filter(cancelled_at__isnull=True)
        .select_related("space", "created_by")
        .order_by("-start_date", "-pk")
    )
    if filters.get("space"):
        blocks = blocks.filter(space=filters["space"])
    if filters.get("date_from"):
        blocks = blocks.filter(end_date__gte=filters["date_from"])
    if filters.get("date_to"):
        blocks = blocks.filter(start_date__lte=filters["date_to"])
    return blocks
