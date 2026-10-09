"""Business-day rules shared by every module that schedules something (RF-28).

A day is a business day when:
- it is not a holiday (Holiday), and
- the library attends that weekday (an active AttentionSchedule exists for it).
  While no attention schedule has been configured yet, Monday to Friday are used.
"""

import datetime

from .models import AttentionSchedule, GeneralParameter, Holiday

DEFAULT_BUSINESS_WEEKDAYS = frozenset({0, 1, 2, 3, 4})  # Monday to Friday
MAX_DAYS_TO_SEARCH = 60


def business_weekdays() -> frozenset[int]:
    configured = AttentionSchedule.objects.filter(is_active=True).values_list(
        "day_of_week", flat=True
    )
    return frozenset(configured) or DEFAULT_BUSINESS_WEEKDAYS


def is_business_day(day: datetime.date) -> bool:
    if day.weekday() not in business_weekdays():
        return False
    return not Holiday.objects.filter(date=day).exists()


def next_business_day(day: datetime.date) -> datetime.date | None:
    """First business day on or after `day` (None if none in the next 60 days)."""
    weekdays = business_weekdays()
    holidays = set(
        Holiday.objects.filter(
            date__gte=day, date__lte=day + datetime.timedelta(days=MAX_DAYS_TO_SEARCH)
        ).values_list("date", flat=True)
    )
    for offset in range(MAX_DAYS_TO_SEARCH + 1):
        candidate = day + datetime.timedelta(days=offset)
        if candidate.weekday() in weekdays and candidate not in holidays:
            return candidate
    return None


def is_within_attention_hours(day: datetime.date, time: datetime.time) -> bool:
    """True if `time` falls inside an attention range for that weekday.

    Without a configured schedule for that weekday there is nothing to check.
    """
    ranges = AttentionSchedule.objects.filter(is_active=True, day_of_week=day.weekday())
    if not ranges.exists():
        return True
    return ranges.filter(opening_time__lte=time, closing_time__gt=time).exists()


def int_parameter(code: str, default: int) -> int:
    """Integer value of a GeneralParameter, or `default` if it is missing or invalid."""
    parameter = GeneralParameter.objects.filter(code=code).first()
    if parameter is None:
        return default
    try:
        return int(parameter.typed_value)
    except (ValueError, KeyError, ArithmeticError, TypeError):
        return default
