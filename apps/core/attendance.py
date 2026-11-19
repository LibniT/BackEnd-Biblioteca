"""Attendance with a QR code in advisories and trainings (decision 7).

The backend signs a token for each approved session; the frontend draws it as a QR at the
end of the session and the attendees scan it with their account. The token only works from
the start of the session until `attendance-qr-hours` (4 by default) later, so a photo of the
QR shared afterwards is useless.
"""

import datetime

from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.system_config.business_days import int_parameter

from .models import AttendanceRecord, RequestStatus, RequestType, ServiceRequest, User

SALT = "attendance-qr"
HOURS_PARAMETER = "attendance-qr-hours"
DEFAULT_HOURS = 4
OPEN_STATUSES = (RequestStatus.APPROVED, RequestStatus.COMPLETED)
# Who may show the QR of a session, besides the facilitator of an advisory.
MANAGE_PERMISSION = {
    RequestType.ADVISORY: "advisories.manage_advisories",
    RequestType.TRAINING: "trainings.manage_requests",
}

INVALID_TOKEN_MESSAGE = "El código QR no es válido."
NOT_OPEN_MESSAGE = "La asistencia de esta sesión no está abierta."


def window(service_request: ServiceRequest) -> tuple[datetime.datetime, datetime.datetime]:
    """From the start of the session until `attendance-qr-hours` later."""
    if service_request.request_type == RequestType.ADVISORY:
        appointment = service_request.advisory
        day, time = appointment.scheduled_date, appointment.start_time
    else:
        training = service_request.training
        day, time = training.desired_date, training.desired_time
    start = timezone.make_aware(datetime.datetime.combine(day, time))
    hours = max(int_parameter(HOURS_PARAMETER, DEFAULT_HOURS), 1)
    return start, start + datetime.timedelta(hours=hours)


def session(pk: int) -> ServiceRequest:
    """An approved (or finished) advisory or training; 404 otherwise."""
    service_request = (
        ServiceRequest.objects.filter(pk=pk, request_type__in=MANAGE_PERMISSION)
        .select_related("advisory", "training")
        .first()
    )
    if service_request is None or service_request.status not in OPEN_STATUSES:
        raise NotFound()
    return service_request


def check_can_manage(user: User, service_request: ServiceRequest) -> None:
    if user.has_perm(MANAGE_PERMISSION[service_request.request_type]):
        return
    if (
        service_request.request_type == RequestType.ADVISORY
        and service_request.advisory.facilitator_id == user.pk
    ):
        return
    raise PermissionDenied()


def issue_token(service_request: ServiceRequest) -> str:
    return signing.dumps({"r": service_request.pk}, salt=SALT)


@transaction.atomic
def register(token: str, user: User) -> tuple[AttendanceRecord, bool]:
    """Record `user` in the session of `token`. Scanning twice keeps the first record.

    Returns (record, created).
    """
    try:
        pk = signing.loads(token, salt=SALT)["r"]
    except (signing.BadSignature, KeyError, TypeError) as exc:
        raise ValidationError({"token": [INVALID_TOKEN_MESSAGE]}) from exc
    try:
        service_request = session(pk)
    except NotFound as exc:
        raise ValidationError({"token": [NOT_OPEN_MESSAGE]}) from exc
    start, end = window(service_request)
    if not start <= timezone.now() <= end:
        raise ValidationError({"token": [NOT_OPEN_MESSAGE]})
    existing = AttendanceRecord.objects.filter(service_request=service_request, user=user).first()
    if existing:
        return existing, False
    try:
        with transaction.atomic():
            record = AttendanceRecord.objects.create(
                service_request=service_request,
                user=user,
                full_name=user.get_full_name().upper(),
                program=user.program,
                semester=user.semester,
            )
    except IntegrityError:  # the same person scanned twice at the same moment
        return AttendanceRecord.objects.get(service_request=service_request, user=user), False
    return record, True
