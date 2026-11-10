"""Read-only queries of the tablets module."""

import datetime

from django.conf import settings
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType
from apps.system_config.business_days import is_business_day

from .models import LoanIncident, OperationalStatus, Tablet, TabletLoan

NEXT_SLOTS_DAYS = 14
NEXT_SLOTS_LIMIT = 3


def loan_slots() -> list[tuple[datetime.time, datetime.time]]:
    """The daily loan blocks of settings.TABLET_LOAN_SLOTS (HU-22)."""
    return [
        (datetime.time.fromisoformat(start), datetime.time.fromisoformat(end))
        for start, end in settings.TABLET_LOAN_SLOTS
    ]


def overlapping_loans(start: datetime.datetime, end: datetime.datetime) -> QuerySet[TabletLoan]:
    """Loans holding their tablet at some moment between two local datetimes.

    A reserved or delivered loan holds its own time range. A delivered loan already
    past its due time (overdue, marked or not yet) holds the tablet until it is
    returned, whatever the range: nobody knows when it will come back.
    """
    # Compared field by field: a date + time sum would be read as UTC by the database.
    starts_before_end = Q(reserved_date__lt=end.date()) | Q(
        reserved_date=end.date(), start_time__lt=end.time()
    )
    ends_after_start = Q(due_date__gt=start.date()) | Q(
        due_date=start.date(), due_time__gt=start.time()
    )
    now = timezone.localtime()
    past_due = Q(due_date__lt=now.date()) | Q(due_date=now.date(), due_time__lte=now.time())
    in_range = Q(
        starts_before_end,
        ends_after_start,
        service_request__status__in=(RequestStatus.APPROVED, RequestStatus.IN_PROGRESS),
    )
    still_out = Q(service_request__status=RequestStatus.OVERDUE) | Q(
        past_due, service_request__status=RequestStatus.IN_PROGRESS
    )
    return TabletLoan.objects.filter(in_range | still_out)


def available_tablets(start: datetime.datetime, end: datetime.datetime) -> QuerySet[Tablet]:
    """Operational tablets without a loan in that range (HU-21 CA3, HU-22)."""
    busy = overlapping_loans(start, end).exclude(tablet=None).values("tablet")
    return Tablet.objects.filter(operational_status=OperationalStatus.OPERATIONAL).exclude(
        pk__in=busy
    )


def day_availability(day: datetime.date) -> list[dict]:
    """Loan blocks of `day` that have not ended, with how many tablets are free (HU-22).

    Empty when the library does not lend that day (holiday or no attention).
    """
    if not is_business_day(day):
        return []
    now = timezone.localtime().replace(tzinfo=None)
    blocks = []
    for start, end in loan_slots():
        start_dt = datetime.datetime.combine(day, start)
        end_dt = datetime.datetime.combine(day, end)
        if end_dt <= now:
            continue
        blocks.append(
            {"start": start, "end": end, "available": available_tablets(start_dt, end_dt).count()}
        )
    return blocks


def next_free_slots(
    day: datetime.date, after: datetime.time, limit: int = NEXT_SLOTS_LIMIT
) -> list[dict]:
    """The next blocks with a free tablet after `after` on `day` (HU-22, CA2)."""
    found = []
    for offset in range(NEXT_SLOTS_DAYS + 1):
        candidate = day + datetime.timedelta(days=offset)
        for block in day_availability(candidate):
            if block["available"] and (offset or block["start"] > after):
                found.append({"date": candidate, **block})
                if len(found) == limit:
                    return found
    return found


def loan_search(filters: dict) -> QuerySet[TabletLoan]:
    """Loans for the staff, by tablet code, user (e-mail, names, id), free text, date,
    one or more statuses, or whether they have incidents (HU-23)."""
    loans = (
        TabletLoan.objects.filter(service_request__request_type=RequestType.TABLET_LOAN)
        .select_related("tablet", "service_request__requester")
        .order_by("-reserved_date", "-start_time", "-pk")
    )
    if filters.get("tablet"):
        loans = loans.filter(tablet__internal_code__iexact=filters["tablet"].strip())
    term = (filters.get("user") or "").strip()
    if term:
        loans = loans.filter(_requester_matches(term))
    term = (filters.get("search") or "").strip()
    if term:
        match = _requester_matches(term) | Q(tablet__internal_code__iexact=term)
        number = term.upper().removeprefix("TB-")
        if number.isdigit():
            match |= Q(pk=int(number))
        loans = loans.filter(match)
    if filters.get("date"):
        loans = loans.filter(reserved_date=filters["date"])
    if filters.get("status"):
        loans = loans.filter(service_request__status__in=filters["status"])
    if filters.get("has_incident") is not None:
        with_incident = Exists(LoanIncident.objects.filter(loan=OuterRef("pk")))
        loans = loans.filter(with_incident if filters["has_incident"] else ~with_incident)
    return loans


def _requester_matches(term: str) -> Q:
    return (
        Q(service_request__requester__email__icontains=term)
        | Q(service_request__requester__first_name__icontains=term)
        | Q(service_request__requester__last_name__icontains=term)
        | Q(service_request__requester__institutional_id__icontains=term)
    )


def incidents(filters: dict) -> QuerySet[LoanIncident]:
    """Loan incidents by type and date range (HU-24)."""
    rows = LoanIncident.objects.select_related(
        "loan__tablet", "loan__service_request__requester", "reported_by"
    ).order_by("-created_at", "-pk")
    if filters.get("type"):
        rows = rows.filter(incident_type=filters["type"])
    if filters.get("from"):
        rows = rows.filter(created_at__date__gte=filters["from"])
    if filters.get("to"):
        rows = rows.filter(created_at__date__lte=filters["to"])
    return rows
