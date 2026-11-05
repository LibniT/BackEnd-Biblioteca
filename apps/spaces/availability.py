"""Availability of a space by day: which time ranges are available, reserved or blocked.

Shared by the public calendar (HU-17), the reservation request (HU-18, to suggest
other times) and the internal management (HU-19, HU-20).

A day is open when the space is active, the date is not a holiday, the library
attends that weekday and the space has opening hours that day (HU-28, CA3). Inside
the opening hours, a block wins over a reservation and a reservation over free time.
No personal data leaves this module: a slot only says its state.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.core.models import RequestStatus
from apps.system_config import business_days
from apps.system_config.models import AttentionSchedule, Holiday

from .models import Space, SpaceBlock, SpaceReservation, SpaceSchedule, SpaceStatus

AVAILABLE = "available"
RESERVED = "reserved"
BLOCKED = "blocked"

MAX_DAYS = 62  # two months: enough for a month view, small enough for one request

CLOSED_SPACE = "El espacio no está disponible."
CLOSED_LIBRARY = "La Biblioteca no atiende ese día."
CLOSED_NO_HOURS = "El espacio no abre ese día."


@dataclass(frozen=True)
class Slot:
    start: datetime.time
    end: datetime.time
    state: str  # AVAILABLE, RESERVED or BLOCKED


@dataclass(frozen=True)
class DayAvailability:
    date: datetime.date
    closed_reason: str | None = None
    slots: tuple[Slot, ...] = field(default_factory=tuple)

    @property
    def is_open(self) -> bool:
        return self.closed_reason is None

    @property
    def day_of_week(self) -> int:
        """0 = Monday … 6 = Sunday, as in DayOfWeek."""
        return self.date.weekday()


# Reservations still holding their time: pending, approved or in progress. Same set as
# find_conflicts() (HU-18), so the calendar and the conflict check always agree.
ACTIVE_REQUEST_STATUSES = (
    RequestStatus.PENDING,
    RequestStatus.APPROVED,
    RequestStatus.IN_PROGRESS,
)


def _holding_time() -> QuerySet:
    """The ONE place that decides which reservations count as taking their time.

    Today the status lives in ServiceRequest; if the team moves it to a field of
    SpaceReservation, only this filter changes.
    """
    return SpaceReservation.objects.filter(service_request__status__in=ACTIVE_REQUEST_STATUSES)


def active_reservations(space: Space, start: datetime.date, end: datetime.date) -> QuerySet:
    """Reservations of `space` between two dates that still hold their time."""
    return _holding_time().filter(space=space, date__range=(start, end))


def future_reservations(space: Space, now: datetime.datetime | None = None) -> QuerySet:
    """Reservations of `space` that still hold their time and have not ended yet."""
    now = now or timezone.localtime()
    return (
        _holding_time()
        .filter(space=space)
        .filter(Q(date__gt=now.date()) | Q(date=now.date(), end_time__gt=now.time()))
        .select_related("service_request__requester")
        .order_by("date", "start_time")
    )


def get_availability(
    space: Space, start: datetime.date, end: datetime.date
) -> list[DayAvailability]:
    """One DayAvailability per date from `start` to `end`, both included.

    Raises ValueError if `end` is before `start` or the range is longer than MAX_DAYS.
    """
    if end < start:
        raise ValueError("The end date cannot be before the start date.")
    if (end - start).days + 1 > MAX_DAYS:
        raise ValueError(f"The range cannot be longer than {MAX_DAYS} days.")

    dates = [start + datetime.timedelta(days=i) for i in range((end - start).days + 1)]
    if space.status != SpaceStatus.ACTIVE:
        return [DayAvailability(day, CLOSED_SPACE) for day in dates]

    holidays = dict(Holiday.objects.filter(date__range=(start, end)).values_list("date", "name"))
    library_weekdays = business_days.business_weekdays()
    library_hours = _ranges_by_weekday(
        AttentionSchedule.objects.filter(is_active=True).values_list(
            "day_of_week", "opening_time", "closing_time"
        )
    )
    space_hours = _ranges_by_weekday(
        SpaceSchedule.objects.filter(space=space, is_active=True).values_list(
            "day_of_week", "start_time", "end_time"
        )
    )
    reservations = {}
    for day, res_start, res_end in active_reservations(space, start, end).values_list(
        "date", "start_time", "end_time"
    ):
        reservations.setdefault(day, []).append((res_start, res_end))
    blocks = list(
        SpaceBlock.objects.filter(
            space=space, cancelled_at__isnull=True, start_date__lte=end, end_date__gte=start
        ).values_list("start_date", "end_date", "start_time", "end_time")
    )

    result = []
    for day in dates:
        weekday = day.weekday()
        if day in holidays:
            result.append(DayAvailability(day, f"Festivo: {holidays[day]}."))
            continue
        if weekday not in library_weekdays:
            result.append(DayAvailability(day, CLOSED_LIBRARY))
            continue
        open_ranges = space_hours.get(weekday, [])
        if weekday in library_hours:
            open_ranges = _intersect(open_ranges, library_hours[weekday])
        if not open_ranges:
            result.append(DayAvailability(day, CLOSED_NO_HOURS))
            continue
        day_blocks = [
            (b_start or datetime.time.min, b_end or datetime.time.max)
            for b_from, b_to, b_start, b_end in blocks
            if b_from <= day <= b_to
        ]
        result.append(
            DayAvailability(day, slots=_slots(open_ranges, day_blocks, reservations.get(day, [])))
        )
    return result


# --- Interval helpers ------------------------------------------------------------------


Range = tuple[datetime.time, datetime.time]


def _ranges_by_weekday(rows: Iterable[tuple[int, datetime.time, datetime.time]]):
    by_day: dict[int, list[Range]] = {}
    for weekday, range_start, range_end in rows:
        by_day.setdefault(weekday, []).append((range_start, range_end))
    return {weekday: _merge(ranges) for weekday, ranges in by_day.items()}


def _merge(ranges: Iterable[Range]) -> list[Range]:
    """Sorted, non-overlapping ranges; touching ranges are joined."""
    merged: list[Range] = []
    for range_start, range_end in sorted(ranges):
        if merged and range_start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], range_end))
        else:
            merged.append((range_start, range_end))
    return merged


def _intersect(first: list[Range], second: list[Range]) -> list[Range]:
    out = []
    for a_start, a_end in first:
        for b_start, b_end in second:
            lo, hi = max(a_start, b_start), min(a_end, b_end)
            if lo < hi:
                out.append((lo, hi))
    return _merge(out)


def _slots(open_ranges: list[Range], blocks: list[Range], reserved: list[Range]):
    """Split the open ranges at every block and reservation edge and label each piece."""
    slots: list[Slot] = []
    for open_start, open_end in open_ranges:
        cuts = {open_start, open_end}
        for range_start, range_end in [*blocks, *reserved]:
            for point in (range_start, range_end):
                if open_start < point < open_end:
                    cuts.add(point)
        points = sorted(cuts)
        for piece_start, piece_end in zip(points, points[1:], strict=False):
            state = AVAILABLE
            if _covers(blocks, piece_start, piece_end):
                state = BLOCKED
            elif _covers(reserved, piece_start, piece_end):
                state = RESERVED
            if slots and slots[-1].state == state and slots[-1].end == piece_start:
                slots[-1] = Slot(slots[-1].start, piece_end, state)
            else:
                slots.append(Slot(piece_start, piece_end, state))
    return tuple(slots)


def _covers(ranges: list[Range], piece_start: datetime.time, piece_end: datetime.time) -> bool:
    return any(r_start <= piece_start and piece_end <= r_end for r_start, r_end in ranges)
