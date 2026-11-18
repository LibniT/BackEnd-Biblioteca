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

from apps.core.models import Modality, RequestType, ServiceRequest

from .models import NOT_INFORMED, StatisticalRecord

logger = logging.getLogger(__name__)

DETAIL_RELATIONS = (
    "training",
    "advisory",
    "space_reservation",
    "tablet_loan",
)


def record_usage(service_request: ServiceRequest) -> None:
    """Create or refresh the request's record, copying the requester's profile now (CA1, CA2)."""
    pk = service_request.pk
    transaction.on_commit(lambda: _save(pk, copy_profile=True))


def update_usage_status(service_request: ServiceRequest) -> None:
    """Refresh the status and service data of the record; the profile copy is kept."""
    pk = service_request.pk
    transaction.on_commit(lambda: _save(pk, copy_profile=False))


def backfill_usage() -> tuple[int, int]:
    """Create the missing records of requests made before HU-25 (CA3).

    Only requests without a record are touched, so running it again creates nothing.
    The profile copied is the requester's current one: the old one was not kept.
    Returns (created, failed).
    """
    missing = ServiceRequest.objects.filter(statistical_records__isnull=True).values_list(
        "pk", flat=True
    )
    created = failed = 0
    for pk in missing.iterator():
        if _save(pk, copy_profile=True):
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
            )
        if service_request.request_type == RequestType.ADVISORY:
            appointment = service_request.advisory
            return _details(
                appointment.need_description,
                appointment.modality,
                _at(appointment.date, appointment.time),
                _at(appointment.date, appointment.end_time) if appointment.end_time else None,
            )
        if service_request.request_type == RequestType.SPACE_RESERVATION:
            reservation = service_request.space_reservation
            return _details(
                reservation.purpose,
                Modality.IN_PERSON,
                _at(reservation.date, reservation.start_time),
                _at(reservation.date, reservation.end_time),
            )
        if service_request.request_type == RequestType.TABLET_LOAN:
            loan = service_request.tablet_loan
            return _details(
                "",
                Modality.IN_PERSON,
                _at(loan.reserved_date, loan.start_time),
                _at(loan.due_date, loan.due_time),
            )
    except ObjectDoesNotExist:
        logger.warning("Request %s has no detail yet.", service_request.pk)
    return {}


def _details(purpose, modality, start, end) -> dict:
    return {
        "purpose": purpose,
        "modality": modality,
        "start_datetime": start,
        "end_datetime": end,
    }


def _at(day: datetime.date, time: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, time))
