"""Read-only queries of the spaces module."""

from django.db.models import Prefetch, QuerySet

from .models import Space, SpaceSchedule, SpaceStatus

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
