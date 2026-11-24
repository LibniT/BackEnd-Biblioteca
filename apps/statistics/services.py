"""Usage records for statistics (RF-25 / HU-25).

Every module calls these two functions from its services when a request is created
or changes status. They write after the transaction commits, so a rolled-back
operation leaves no record, and they never raise: a failure is logged and the
operation that called them goes on.
"""

import datetime
import logging

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.utils import timezone

from apps.core.models import Campus, Modality, RequestStatus, RequestType, ServiceRequest

from .models import NOT_INFORMED, StatisticalRecord

logger = logging.getLogger(__name__)

DETAIL_RELATIONS = (
    "training",
    "advisory",
    "space_reservation",
    "tablet_loan",
)
# The staff's first answer to a request: approve, reject or propose another date.
ANSWER_STATUSES = (
    RequestStatus.APPROVED,
    RequestStatus.REJECTED,
    RequestStatus.RESCHEDULE_PROPOSED,
)
CAMPUS_LABELS = dict(Campus.choices)


def record_usage(service_request: ServiceRequest) -> None:
    """Create or refresh the request's record, copying the requester's profile now (CA1, CA2)."""
    pk = service_request.pk
    transaction.on_commit(lambda: _save(pk, copy_profile=True))


def update_usage_status(service_request: ServiceRequest) -> None:
    """Refresh the status and service data of the record; the profile copy is kept."""
    pk = service_request.pk
    transaction.on_commit(lambda: _save(pk, copy_profile=False))


def backfill_usage(*, refresh: bool = False) -> tuple[int, int]:
    """Create the missing records of requests made before HU-25 (CA3).

    Only requests without a record are touched, so running it again creates nothing.
    The profile copied is the requester's current one: the old one was not kept.
    With `refresh`, every existing record also recomputes its service data (campus,
    topic, times, rating) and keeps its profile copy. Returns (saved, failed).
    """
    requests = ServiceRequest.objects.all()
    if not refresh:
        requests = requests.filter(statistical_records__isnull=True)
    created = failed = 0
    for pk in requests.values_list("pk", flat=True).iterator():
        has_record = StatisticalRecord.objects.filter(service_request_id=pk).exists()
        if _save(pk, copy_profile=not has_record):
            created += 1
        else:
            failed += 1
    return created, failed


def _save(service_request_id: int, *, copy_profile: bool) -> bool:
    """Write the record; True if it was saved. Never raises."""
    try:
        service_request = (
            ServiceRequest.objects.select_related("requester", *DETAIL_RELATIONS)
            .filter(pk=service_request_id)
            .first()
        )
        if service_request is None:
            logger.warning("Usage record skipped: request %s does not exist.", service_request_id)
            return False
        values = {
            "service_id": service_request.service_id,
            "request_type": service_request.request_type,
            "final_status": service_request.status,
            "response_hours": response_hours(service_request),
            **service_details(service_request),
        }
        record = StatisticalRecord.objects.filter(service_request=service_request).first()
        if record is None or copy_profile:
            values |= profile_snapshot(service_request.requester)
        StatisticalRecord.objects.update_or_create(service_request=service_request, defaults=values)
        return True
    except Exception:
        logger.exception("Could not save the usage record of request %s.", service_request_id)
        return False


def profile_snapshot(user) -> dict:
    """The requester's profile as it is now; a missing value is saved as «No informado»."""
    return {
        "user": user,
        "user_type": user.user_type,
        "program": user.program or NOT_INFORMED,
        "department": user.department or NOT_INFORMED,
        "semester": user.semester or NOT_INFORMED,
    }


def service_details(service_request: ServiceRequest) -> dict:
    """Purpose, modality and dates of the service, read from the module's detail table."""
    try:
        if service_request.request_type == RequestType.TRAINING:
            training = service_request.training
            return _details(
                training.objective,
                training.modality,
                _at(training.desired_date, training.desired_time),
                None,
                training,
                topic=training.training_line.name,
                rating=getattr(training, "quality_rating", None),
            )
        if service_request.request_type == RequestType.ADVISORY:
            appointment = service_request.advisory
            return _details(
                appointment.need_description,
                appointment.modality,
                _at(appointment.date, appointment.time),
                _at(appointment.date, appointment.end_time) if appointment.end_time else None,
                appointment,
                topic=appointment.topic.name,
                rating=appointment.quality_rating,
            )
        if service_request.request_type == RequestType.SPACE_RESERVATION:
            reservation = service_request.space_reservation
            return _details(
                reservation.purpose,
                Modality.IN_PERSON,
                _at(reservation.date, reservation.start_time),
                _at(reservation.date, reservation.end_time),
                reservation,
            )
        if service_request.request_type == RequestType.TABLET_LOAN:
            loan = service_request.tablet_loan
            return _details(
                "",
                Modality.IN_PERSON,
                _at(loan.reserved_date, loan.start_time),
                _at(loan.due_date, loan.due_time),
                loan,
                loan_hours=_loan_hours(loan),
            )
    except ObjectDoesNotExist:
        logger.warning("Request %s has no detail yet.", service_request.pk)
    return {}


def _details(purpose, modality, start, end, detail=None, **extra) -> dict:
    """`detail` is the module's row: its `campus` (from «Tus datos») or, without one, the
    requester's profile."""
    campus = getattr(detail, "campus", "")
    if not campus and detail is not None:
        campus = detail.service_request.requester.campus
    return {
        "purpose": purpose,
        "modality": modality,
        "start_datetime": start,
        "end_datetime": end,
        "campus": CAMPUS_LABELS.get(campus, NOT_INFORMED),
        **extra,
    }


def response_hours(service_request: ServiceRequest) -> float | None:
    """Hours from the request until the staff first answered it; None while unanswered.

    Tablets are left out: they are reserved at once, nobody answers them.
    """
    if service_request.request_type == RequestType.TABLET_LOAN:
        return None
    answer = (
        service_request.history.filter(new_status__in=ANSWER_STATUSES)
        .exclude(changed_by=service_request.requester_id)
        .exclude(changed_by=None)
        .order_by("created_at", "pk")
        .first()
    )
    if answer is None:
        return None
    return _hours(service_request.created_at, answer.created_at)


def _hours(start: datetime.datetime, end: datetime.datetime) -> float:
    return round((end - start).total_seconds() / 3600, 2)


def _loan_hours(loan) -> float | None:
    delivery = getattr(loan, "delivery", None)
    returned = getattr(loan, "return_record", None)
    if delivery is None or returned is None:
        return None
    return _hours(delivery.delivered_at, returned.returned_at)


def _at(day: datetime.date, time: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, time))
