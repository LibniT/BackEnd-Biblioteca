"""Indicators of service use (RF-26 / HU-26). Every count is done by the database."""

import datetime
from collections import defaultdict

from django.db.models import Avg, Count, Q, QuerySet
from django.db.models.functions import ExtractIsoWeekDay, TruncMonth
from django.utils import timezone

from apps.core.models import (
    AttendanceRecord,
    DayOfWeek,
    Modality,
    RequestStatus,
    RequestType,
    UserType,
)
from apps.system_config.business_days import int_parameter

from .models import NOT_INFORMED, StatisticalRecord

# Dimension: (field, labels of its values; None = the value is already readable).
DIMENSIONS = {
    "by_service": ("request_type", dict(RequestType.choices)),
    "by_status": ("final_status", dict(RequestStatus.choices)),
    "by_user_type": ("user_type", dict(UserType.choices)),
    "by_program": ("program", None),
    "by_department": ("department", None),
    "by_modality": ("modality", dict(Modality.choices)),
    "by_campus": ("campus", None),
}
FILTER_FIELDS = {
    "service": "request_type",
    "status": "final_status",
    "user_type": "user_type",
    "program": "program",
    "department": "department",
    "campus": "campus",
    "modality": "modality",
}
# The staff answer spaces, advisories and trainings; tablets are reserved at once.
ANSWERED_SERVICES = (RequestType.SPACE_RESERVATION, RequestType.ADVISORY, RequestType.TRAINING)


def usage_records(filters: dict) -> QuerySet[StatisticalRecord]:
    """Records whose service happens between `from` and `to`, both days included.

    `to` covers its whole day in the local time zone (America/Bogota).
    """
    start = _local_midnight(filters["from"])
    end = _local_midnight(filters["to"] + datetime.timedelta(days=1))
    records = StatisticalRecord.objects.filter(start_datetime__gte=start, start_datetime__lt=end)
    for param, field in FILTER_FIELDS.items():
        if filters.get(param):
            records = records.filter(**{field: filters[param]})
    return records


def summary(records: QuerySet[StatisticalRecord]) -> dict:
    """Total, distinct users and one series per dimension, ready for a chart:
    {"labels", "values"}. The crosses by service are keyed by the labels of by_service."""
    # Count(distinct) skips records without a user.
    result = records.aggregate(
        total=Count("id"),
        unique_users=Count("user", distinct=True),
        average_rating=Avg("rating"),
        rated=Count("rating"),
    )
    result["average_rating"] = _rounded(result["average_rating"])
    for name, (field, labels) in DIMENSIONS.items():
        rows = records.values(field).annotate(count=Count("id")).order_by("-count", field)
        result[name] = _series((_label(row[field], labels), row["count"]) for row in rows)
    months = (
        records.annotate(month=TruncMonth("start_datetime"))
        .values("month")
        .annotate(count=Count("id"))
        .order_by("month")
    )
    result["by_month"] = _series((f"{row['month']:%Y-%m}", row["count"]) for row in months)
    result["by_semester"] = _by_semester(months)
    result["by_service_month"] = _by_service(
        records.annotate(month=TruncMonth("start_datetime")),
        "month",
        lambda month: f"{month:%Y-%m}",
        order=("month",),
    )
    result["by_service_department"] = _by_service(
        records, "department", lambda value: _label(value, None), order=("-count", "department")
    )
    # Only advisories and trainings have a topic.
    topics = records.exclude(topic="").values("topic").annotate(count=Count("id"))
    result["by_topic"] = _series(
        (row["topic"], row["count"]) for row in topics.order_by("-count", "topic")
    )
    result["by_weekday"] = _by_weekday(records)
    result["response_hours"] = _response_hours(records)
    result["tablet_loans"] = _tablet_loans(records)
    result |= _attendance(records)
    return result


def _by_weekday(records) -> dict:
    """Uses by day of the week, Monday to Sunday, in local time (the staff dashboard)."""
    rows = (
        records.annotate(day=ExtractIsoWeekDay("start_datetime"))
        .values("day")
        .annotate(count=Count("id"))
    )
    counts = {row["day"]: row["count"] for row in rows if row["day"]}
    # ISO weekdays are 1 = Monday … 7 = Sunday; DayOfWeek is 0 = Monday.
    return _series((label, counts.get(value + 1, 0)) for value, label in DayOfWeek.choices)


def _response_hours(records) -> dict:
    """Average hours until the staff's first answer, by service (labels of by_service)."""
    services = dict(RequestType.choices)
    rows = (
        records.filter(request_type__in=ANSWERED_SERVICES, response_hours__isnull=False)
        .values("request_type")
        .annotate(average=Avg("response_hours"))
        .order_by("request_type")
    )
    return {
        "labels": [services[row["request_type"]] for row in rows],
        "values": [_rounded(row["average"]) for row in rows],
    }


def _tablet_loans(records) -> dict:
    """Returned loans: average hours, how many lasted up to `tablet-loan-hours` and how
    many came back before a full hour."""
    standard = int_parameter("tablet-loan-hours", 3)
    loans = records.filter(request_type=RequestType.TABLET_LOAN, loan_hours__isnull=False)
    data = loans.aggregate(
        returned=Count("id"),
        average_hours=Avg("loan_hours"),
        up_to_standard=Count("id", filter=Q(loan_hours__lte=standard)),
        under_one_hour=Count("id", filter=Q(loan_hours__lt=1)),
    )
    return {**data, "average_hours": _rounded(data["average_hours"]), "standard_hours": standard}


def _attendance(records) -> dict:
    """People who attended advisories and trainings (QR or by hand) in the period."""
    attended = AttendanceRecord.objects.filter(service_request__statistical_records__in=records)
    services = dict(RequestType.choices)
    rows = (
        attended.values("service_request__request_type")
        .annotate(count=Count("id"))
        .order_by("service_request__request_type")
    )
    pairs = [(services[row["service_request__request_type"]], row["count"]) for row in rows]
    return {"attendees": sum(count for _, count in pairs), "attendees_by_service": _series(pairs)}


def _rounded(value) -> float | None:
    return round(value, 2) if value is not None else None


def _by_semester(months) -> dict:
    """The monthly counts grouped by semester (table 2.7): 2026-1 is January to June,
    2026-2 July to December."""
    semesters: dict[str, int] = {}
    for row in months:
        label = f"{row['month']:%Y}-{1 if row['month'].month <= 6 else 2}"
        semesters[label] = semesters.get(label, 0) + row["count"]
    return _series(semesters.items())


def _by_service(records, field: str, label, order: tuple) -> dict:
    """{service label: series of `field`} in a single query."""
    services = dict(RequestType.choices)
    rows = (
        records.values("request_type", field)
        .annotate(count=Count("id"))
        .order_by("request_type", *order)
    )
    crossed = defaultdict(list)
    for row in rows:
        crossed[_label(row["request_type"], services)].append((label(row[field]), row["count"]))
    return {service: _series(pairs) for service, pairs in crossed.items()}


def _series(pairs) -> dict:
    pairs = list(pairs)
    return {"labels": [label for label, _ in pairs], "values": [value for _, value in pairs]}


def _label(value, labels) -> str:
    if not value:
        return NOT_INFORMED
    return labels.get(value, value) if labels else value


def _local_midnight(day: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))
