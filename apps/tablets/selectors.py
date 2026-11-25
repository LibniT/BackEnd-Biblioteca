"""Read-only queries of the tablets module."""

import datetime

from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType
from apps.system_config.business_days import int_parameter, is_business_day
from apps.system_config.models import AttentionSchedule

from .models import LoanIncident, OperationalStatus, Tablet, TabletLoan

NEXT_SLOTS_LIMIT = 3
STEP = datetime.timedelta(minutes=30)
# Table 2.4, used only while no opening hours are configured (seed_library_data loads them).
DEFAULT_OPENING = (datetime.time(7), datetime.time(21))

# General parameters (system_config), seeded by tablets.0003.
LOAN_HOURS_PARAMETER = "tablet-loan-hours"
MAX_LOAN_HOURS_PARAMETER = "tablet-max-loan-hours"
MAX_DAYS_AHEAD_PARAMETER = "tablet-max-days-ahead"
PICKUP_MINUTES_PARAMETER = "tablet-pickup-minutes"


def loan_hours() -> int:
    """Answer 1.8: a loan lasts 3 hours, 4 at most."""
    return max(int_parameter(LOAN_HOURS_PARAMETER, 3), 1)


def max_loan_hours() -> int:
    return max(int_parameter(MAX_LOAN_HOURS_PARAMETER, 4), loan_hours())


def max_days_ahead() -> int:
    return max(int_parameter(MAX_DAYS_AHEAD_PARAMETER, 7), 0)


def pickup_minutes() -> int:
    return max(int_parameter(PICKUP_MINUTES_PARAMETER, 60), 0)


def opening_ranges(day: datetime.date) -> list[tuple[datetime.time, datetime.time]]:
    """The library's opening ranges that day; empty when it does not lend (holiday)."""
    if not is_business_day(day):
        return []
    configured = AttentionSchedule.objects.filter(is_active=True)
    if not configured.exists():
        return [DEFAULT_OPENING]
    return list(
        configured.filter(day_of_week=day.weekday())
        .order_by("opening_time")
        .values_list("opening_time", "closing_time")
    )


def overlapping_loans(start: datetime.datetime, end: datetime.datetime) -> QuerySet[TabletLoan]:
    """Loans holding their tablet at some moment between two local datetimes.

    A reserved loan holds its own time range. A delivered loan holds its tablet from now
    (it may have been handed over before its start) until its due time, and one already
    past its due time (overdue, marked or not yet) until it is returned, whatever the
    range: nobody knows when it will come back. The ranges asked about start now or later.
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
        starts_before_end, ends_after_start, service_request__status=RequestStatus.APPROVED
    )
    delivered = Q(ends_after_start, service_request__status=RequestStatus.IN_PROGRESS)
    still_out = Q(service_request__status=RequestStatus.OVERDUE) | Q(
        past_due, service_request__status=RequestStatus.IN_PROGRESS
    )
    return TabletLoan.objects.filter(in_range | delivered | still_out)


def operational_count() -> int:
    return Tablet.objects.filter(operational_status=OperationalStatus.OPERATIONAL).count()


def free_count(start: datetime.datetime, end: datetime.datetime) -> int:
    """How many more loans fit in that range: operational tablets minus the most loans
    holding one at the same moment (reserved ones have no tablet until delivery,
    decision 8). Two loans one after the other inside the range need only one tablet."""
    tablets = operational_count()
    events = []
    rows = overlapping_loans(start, end).values_list(
        "reserved_date", "start_time", "due_date", "due_time", "service_request__status"
    )
    for reserved_date, start_time, due_date, due_time, status in rows:
        loan_start = datetime.datetime.combine(reserved_date, start_time)
        loan_end = datetime.datetime.combine(due_date, due_time)
        if status != RequestStatus.APPROVED:
            loan_start = start  # out already: held from the start of the range
        if status == RequestStatus.OVERDUE or loan_end <= start:
            loan_end = end  # past its due time: held until it comes back
        events += [(max(loan_start, start), 1), (min(loan_end, end), -1)]
    held = peak = 0
    # At the same moment a loan that ends frees its tablet before the next one starts.
    for _moment, change in sorted(events):
        held += change
        peak = max(peak, held)
    return max(tablets - peak, 0)


def day_availability(day: datetime.date, hours: int | None = None) -> list[dict]:
    """Start times of `day` every 30 minutes for a loan of `hours` that ends before the
    library closes, with how many tablets are free (HU-22). Only those not started yet."""
    length = datetime.timedelta(hours=hours or loan_hours())
    now = timezone.localtime().replace(tzinfo=None, second=0, microsecond=0)
    starts = []
    for opening, closing in opening_ranges(day):
        start = datetime.datetime.combine(day, opening)
        while start + length <= datetime.datetime.combine(day, closing):
            if start >= now:
                end = start + length
                starts.append(
                    {"start": start.time(), "end": end.time(), "available": free_count(start, end)}
                )
            start += STEP
    return starts


def next_free_slots(
    day: datetime.date, after: datetime.time, hours: int, limit: int = NEXT_SLOTS_LIMIT
) -> list[dict]:
    """The next start times with a free tablet after `after` on `day`, within the days a
    loan can be requested (HU-22, CA2)."""
    found = []
    last = timezone.localdate() + datetime.timedelta(days=max_days_ahead())
    candidate = day
    while candidate <= last:
        for block in day_availability(candidate, hours):
            if block["available"] and (candidate > day or block["start"] > after):
                found.append({"date": candidate, **block})
                if len(found) == limit:
                    return found
        candidate += datetime.timedelta(days=1)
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
