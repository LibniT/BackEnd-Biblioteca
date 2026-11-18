"""Indicators of service use (RF-26 / HU-26). Every count is done by the database."""

import datetime
from collections import defaultdict

from django.db.models import Count, QuerySet
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.core.models import Modality, RequestStatus, RequestType, UserType

from .models import NOT_INFORMED, StatisticalRecord

# Dimension: (field, labels of its values; None = the value is already readable).
DIMENSIONS = {
    "by_service": ("request_type", dict(RequestType.choices)),
    "by_status": ("final_status", dict(RequestStatus.choices)),
    "by_user_type": ("user_type", dict(UserType.choices)),
    "by_program": ("program", None),
    "by_department": ("department", None),
    "by_modality": ("modality", dict(Modality.choices)),
}
FILTER_FIELDS = {
    "service": "request_type",
    "status": "final_status",
    "user_type": "user_type",
    "program": "program",
    "modality": "modality",
}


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
    result = records.aggregate(total=Count("id"), unique_users=Count("user", distinct=True))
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
    return result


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
