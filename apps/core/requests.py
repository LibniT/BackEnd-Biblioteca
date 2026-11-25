"""«Mis solicitudes» (HU-08): one list for the requests of every service.

The status of every request already lives in ServiceRequest with the same values
for all services, so the list is a single query. Each service only adds a title
and the date the service is scheduled for, read from its detail table.
"""

import datetime
from dataclasses import dataclass

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Prefetch, QuerySet
from django.utils import timezone

from .models import RequestType, ServiceRequest, ServiceRequestHistory

# Detail tables and what their titles need, joined in the same query.
DETAIL_RELATIONS = (
    "training__training_line",
    "advisory__topic",
    "space_reservation__space",
    "tablet_loan__tablet",
)


@dataclass(frozen=True)
class RequestSummary:
    id: int
    service: str
    service_label: str
    title: str
    status: str
    status_label: str
    created_at: datetime.datetime
    scheduled_for: datetime.datetime | None


def user_requests(user, *, status=None, service=None) -> QuerySet[ServiceRequest]:
    """The user's requests, newest first, with their details joined (no N+1)."""
    requests = ServiceRequest.objects.filter(requester=user).select_related(*DETAIL_RELATIONS)
    if status:
        requests = requests.filter(status=status)
    if service:
        requests = requests.filter(request_type=service)
    return requests.order_by("-created_at", "-pk")


def request_detail(user, pk) -> ServiceRequest | None:
    """One of the user's requests with its history; None if it is not theirs."""
    return (
        user_requests(user)
        .select_related("service", "advisory__facilitator")
        .prefetch_related(
            Prefetch("history", ServiceRequestHistory.objects.select_related("changed_by"))
        )
        .filter(pk=pk)
        .first()
    )


def summarize(service_request: ServiceRequest) -> RequestSummary:
    title, scheduled_for = _title_and_date(service_request)
    return RequestSummary(
        id=service_request.pk,
        service=service_request.request_type,
        service_label=service_request.get_request_type_display(),
        title=title,
        status=service_request.status,
        status_label=service_request.get_status_display(),
        created_at=service_request.created_at,
        scheduled_for=scheduled_for,
    )


def _title_and_date(service_request: ServiceRequest):
    label = service_request.get_request_type_display()
    try:
        if service_request.request_type == RequestType.TRAINING:
            training = service_request.training
            return (
                f"{label}: {training.training_line.name}",
                _at(training.desired_date, training.desired_time),
            )
        if service_request.request_type == RequestType.ADVISORY:
            appointment = service_request.advisory
            return f"{label}: {appointment.topic.name}", _at(appointment.date, appointment.time)
        if service_request.request_type == RequestType.SPACE_RESERVATION:
            reservation = service_request.space_reservation
            return (
                f"{label}: {reservation.space.name}",
                _at(reservation.date, reservation.start_time),
            )
        if service_request.request_type == RequestType.TABLET_LOAN:
            loan = service_request.tablet_loan
            tablet = f" {loan.tablet.internal_code}" if loan.tablet_id else ""
            return f"{label}{tablet}", _at(loan.reserved_date, loan.start_time)
    except ObjectDoesNotExist:
        pass
    return label, None


def _at(day: datetime.date, time: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, time))


def service_details(service_request: ServiceRequest) -> dict:
    """What the user asked for, as shown in the detail of «Mis solicitudes» (HU-08, CA2)."""
    try:
        if service_request.request_type == RequestType.TRAINING:
            training = service_request.training
            return {
                "training_line": training.training_line.name,
                "modality": training.get_modality_display(),
                "desired_date": training.desired_date,
                "desired_time": training.desired_time,
                "proposed_date": training.proposed_date,
                "proposed_time": training.proposed_time,
                "objective": training.objective,
                "group_or_subject": training.group_or_subject,
                "estimated_participants": training.estimated_participants,
            }
        if service_request.request_type == RequestType.ADVISORY:
            appointment = service_request.advisory
            facilitator = appointment.facilitator
            return {
                "topic": appointment.topic.name,
                "facilitator": facilitator.get_full_name() if facilitator else None,
                "facilitator_id": appointment.facilitator_id,
                "modality": appointment.get_modality_display(),
                "desired_date": appointment.desired_date,
                "desired_time": appointment.desired_time,
                "date": appointment.scheduled_date,
                "start_time": appointment.start_time,
                "end_time": appointment.end_time,
                "virtual_link": appointment.virtual_link,
                "group_size": appointment.group_size,
                "need_description": appointment.need_description,
            }
        if service_request.request_type == RequestType.SPACE_RESERVATION:
            reservation = service_request.space_reservation
            return {
                "space": reservation.space.name,
                "space_id": reservation.space_id,
                "date": reservation.date,
                "start_time": reservation.start_time,
                "end_time": reservation.end_time,
                "purpose": reservation.purpose,
                "estimated_attendees": reservation.estimated_attendees,
                "support_resources": reservation.support_resources,
                "additional_requirements": reservation.additional_requirements,
            }
        if service_request.request_type == RequestType.TABLET_LOAN:
            loan = service_request.tablet_loan
            return {
                "tablet": loan.tablet.internal_code if loan.tablet_id else None,
                "date": loan.reserved_date,
                "start_time": loan.start_time,
                "due_date": loan.due_date,
                "due_time": loan.due_time,
            }
    except ObjectDoesNotExist:
        pass
    return {}
