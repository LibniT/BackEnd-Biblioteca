"""Advisory requests (RF-14, RF-15), as the librarian answered (1.1 and decision 2).

The user asks for a topic, a date and an hour; the request waits (PENDING) until the
librarian approves it and sets the date, the hours, who attends it and, if virtual, the
link. Rescheduling cancels the request at once and opens a new one that is approved again.
The status lives in ServiceRequest (RF-08): APPROVED = scheduled, COMPLETED = recorded by
the facilitator (attended True or False).
"""

import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

from apps.core.models import (
    Modality,
    ReasonCategory,
    RequestStatus,
    RequestType,
    ServiceRequest,
    User,
)
from apps.core.services import change_status, close_each, note_change, open_request
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.system_config.business_days import (
    cancel_error,
    cancel_hours,
    int_parameter,
    is_business_day,
    is_within_attention_range,
)
from apps.system_config.models import AcademicPeriod

from .models import AdvisoryAppointment

# General parameters (system_config), seeded by advisories.0007.
DURATION_PARAMETER = "advisory-duration-minutes"
DEFAULT_DURATION_MINUTES = 60
MAX_GROUP_PARAMETER = "advisory-max-group"
DEFAULT_MAX_GROUP = 5

ACTIVE = (RequestStatus.PENDING, RequestStatus.APPROVED)
PAST_DATE_MESSAGE = "La fecha ya pasó."
NOT_BUSINESS_DAY_MESSAGE = "El {day:%d/%m/%Y} no es un día hábil de la Biblioteca."
OUT_OF_HOURS_MESSAGE = "La hora está fuera del horario de atención de la Biblioteca."
OUT_OF_PERIOD_MESSAGE = "La fecha está fuera de los periodos académicos activos."
LINK_REQUIRED_MESSAGE = "Una asesoría virtual necesita el enlace de la sesión."
FACILITATOR_BUSY_MESSAGE = "El facilitador ya tiene otra asesoría aprobada en ese horario."
NOT_ACTIVE_MESSAGE = "La solicitud no está pendiente ni aprobada."
RECORD_TOO_EARLY_MESSAGE = "Solo puedes registrar el resultado después de la hora de inicio."
NOT_ATTENDED_MESSAGE = "Solo puedes calificar una asesoría a la que asististe."
ALREADY_RATED_MESSAGE = "Ya calificaste esta asesoría."


class InvalidTransition(APIException):
    """The action is not allowed from the request's current status (409)."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "La solicitud no permite esa acción en su estado actual."
    default_code = "invalid_transition"


def duration_minutes() -> int:
    return max(int_parameter(DURATION_PARAMETER, DEFAULT_DURATION_MINUTES), 5)


def max_group_size() -> int:
    return max(int_parameter(MAX_GROUP_PARAMETER, DEFAULT_MAX_GROUP), 1)


def _aware(day: datetime.date, time: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, time))


def calendar_error(day: datetime.date, start: datetime.time, end: datetime.time) -> str | None:
    """Why the library cannot attend on that day and hours, or None.

    Holidays and institutional events are loaded as holidays; with active academic
    periods configured, the date must fall in one of them (answer 1.1).
    """
    if not is_business_day(day):
        return NOT_BUSINESS_DAY_MESSAGE.format(day=day)
    if not is_within_attention_range(day, start, end):
        return OUT_OF_HOURS_MESSAGE
    periods = AcademicPeriod.objects.filter(is_active=True)
    if periods.exists() and not periods.filter(start_date__lte=day, end_date__gte=day).exists():
        return OUT_OF_PERIOD_MESSAGE
    return None


def _context(appointment: AdvisoryAppointment, reason: str = "") -> dict:
    return {
        "topic": appointment.topic.name,
        "facilitator": (
            appointment.facilitator.get_full_name() if appointment.facilitator else "por asignar"
        ),
        "modality": appointment.get_modality_display(),
        "date": appointment.date.strftime("%d/%m/%Y"),
        "start_time": appointment.time.strftime("%H:%M"),
        "end_time": appointment.end_time.strftime("%H:%M") if appointment.end_time else "",
        "virtual_link": appointment.virtual_link,
        "cancel_hours": cancel_hours(),
        "reason": reason,
    }


def _lock(appointment: AdvisoryAppointment) -> ServiceRequest:
    return (
        ServiceRequest.objects.select_for_update()
        .select_related("requester")
        .get(pk=appointment.service_request_id)
    )


def _reload(appointment: AdvisoryAppointment) -> AdvisoryAppointment:
    return AdvisoryAppointment.objects.select_related(
        "topic", "facilitator", "service_request__requester"
    ).get(pk=appointment.pk)


def _check_status(service_request: ServiceRequest, allowed, action: str) -> None:
    if service_request.status not in allowed:
        raise InvalidTransition(
            f"No se puede {action} una solicitud en estado "
            f"{service_request.get_status_display().lower()}."
        )


# --- Requester ---------------------------------------------------------------------------


@transaction.atomic
def request_appointment(user, data: dict, *, rescheduled_from=None) -> AdvisoryAppointment:
    """Register the request as PENDING and notify the requester. `data` is validated."""
    service_request = open_request(
        requester=user,
        request_type=RequestType.ADVISORY,
        status=RequestStatus.PENDING,
        actor=user,
        reason=(
            f"Reprogramación de la solicitud #{rescheduled_from.service_request_id}."
            if rescheduled_from
            else "Solicitud creada por el usuario."
        ),
    )
    appointment = AdvisoryAppointment.objects.create(
        service_request=service_request, rescheduled_from=rescheduled_from, **data
    )
    event = EventType.REQUEST_MODIFIED if rescheduled_from else EventType.REQUEST_CREATED
    notify(event, user, _context(appointment), service_request)
    return appointment


def _requester_deadline(service_request, appointment: AdvisoryAppointment) -> None:
    """The deadline binds a scheduled advisory; a pending request can always be withdrawn."""
    if service_request.status != RequestStatus.APPROVED:
        return
    if message := cancel_error(_aware(appointment.date, appointment.time)):
        raise ValidationError({"detail": [message]})


@transaction.atomic
def cancel_appointment(
    appointment: AdvisoryAppointment, actor, *, reason="", by_requester, reason_category=""
):
    """Cancel a pending or approved request. The requester only until `cancel-min-hours`
    before the date (table 2.5) and the reason is optional; the staff at any time, with
    a reason. `reason_category` is the staff's closed reason; the requester's is fixed."""
    reason = (reason or "").strip()
    if not by_requester and not reason:
        raise ValidationError({"reason": ["Indica el motivo de la cancelación."]})
    service_request = _lock(appointment)
    _check_status(service_request, ACTIVE, "cancelar")
    appointment = _reload(appointment)
    if by_requester:
        _requester_deadline(service_request, appointment)
    reason = reason or "Cancelada por el usuario."
    if by_requester:
        reason_category = ReasonCategory.CANCELLED_BY_USER
    change_status(
        service_request,
        actor,
        RequestStatus.CANCELLED,
        reason,
        close=True,
        reason_category=reason_category,
    )
    appointment.cancelled_at = timezone.now()
    appointment.save(update_fields=["cancelled_at", "updated_at"])
    notify(
        EventType.REQUEST_CANCELLED,
        service_request.requester,
        _context(appointment, reason),
        service_request,
    )
    return appointment


@transaction.atomic
def reschedule_appointment(appointment: AdvisoryAppointment, user, changes: dict):
    """Decision 2: the request is cancelled at once and a new one, marked as a
    rescheduling, waits for approval again. `changes` holds the new desired date and
    time (validated), and may change other fields of the form."""
    service_request = _lock(appointment)
    _check_status(service_request, ACTIVE, "reprogramar")
    appointment = _reload(appointment)
    _requester_deadline(service_request, appointment)
    data = {field: getattr(appointment, field) for field in FORM_FIELDS} | changes
    new = request_appointment(user, data, rescheduled_from=appointment)
    change_status(
        service_request,
        user,
        RequestStatus.CANCELLED,
        f"Reprogramada por el usuario: nueva solicitud #{new.service_request_id}.",
        close=True,
        reason_category=ReasonCategory.CANCELLED_BY_USER,
    )
    appointment.cancelled_at = timezone.now()
    appointment.save(update_fields=["cancelled_at", "updated_at"])
    return new


# The request's form, copied to the new request when it is rescheduled.
FORM_FIELDS = (
    "topic",
    "modality",
    "need_description",
    "desired_date",
    "desired_time",
    "education_level",
    "faculty",
    "program",
    "semester",
    "subject",
    "group_size",
    "members",
    "contact_phone",
)


# --- Librarian -----------------------------------------------------------------------------


@transaction.atomic
def approve_appointment(
    appointment: AdvisoryAppointment,
    actor,
    *,
    scheduled_date: datetime.date,
    start_time: datetime.time,
    end_time: datetime.time | None = None,
    facilitator=None,
    virtual_link: str = "",
    reason: str = "",
) -> AdvisoryAppointment:
    """Set the date, hours, facilitator (the approver by default) and link (HU-14)."""
    service_request = _lock(appointment)
    _check_status(service_request, (RequestStatus.PENDING,), "aprobar")
    appointment = _reload(appointment)
    if end_time is None:
        end = datetime.datetime.combine(scheduled_date, start_time) + datetime.timedelta(
            minutes=duration_minutes()
        )
        if end.date() != scheduled_date:
            raise ValidationError({"start_time": ["La asesoría debe terminar el mismo día."]})
        end_time = end.time()
    if end_time <= start_time:
        raise ValidationError({"end_time": ["La hora de fin debe ser posterior a la de inicio."]})
    if _aware(scheduled_date, start_time) <= timezone.now():
        raise ValidationError({"scheduled_date": [PAST_DATE_MESSAGE]})
    if message := calendar_error(scheduled_date, start_time, end_time):
        raise ValidationError({"scheduled_date": [message]})
    virtual_link = (virtual_link or "").strip()
    if appointment.modality == Modality.VIRTUAL and not virtual_link:
        raise ValidationError({"virtual_link": [LINK_REQUIRED_MESSAGE]})

    facilitator = facilitator or actor
    # Locked so two approvals for the same facilitator are checked one after the other.
    User.objects.select_for_update().filter(pk=facilitator.pk).exists()
    busy = AdvisoryAppointment.objects.filter(
        facilitator=facilitator,
        scheduled_date=scheduled_date,
        start_time__lt=end_time,
        end_time__gt=start_time,
        service_request__status=RequestStatus.APPROVED,
    )
    if busy.exists():
        raise ValidationError({"start_time": [FACILITATOR_BUSY_MESSAGE]})

    appointment.scheduled_date, appointment.start_time = scheduled_date, start_time
    appointment.end_time = end_time
    appointment.facilitator = facilitator
    appointment.virtual_link = virtual_link
    appointment.save()
    note = (reason or "").strip()
    change_status(
        service_request,
        actor,
        RequestStatus.APPROVED,
        f"Aprobada para el {scheduled_date:%d/%m/%Y} de {start_time:%H:%M} a {end_time:%H:%M}."
        + (f" {note}" if note else ""),
    )
    notify(
        EventType.REQUEST_APPROVED,
        service_request.requester,
        _context(appointment, note),
        service_request,
    )
    return appointment


@transaction.atomic
def reject_appointment(appointment: AdvisoryAppointment, actor, reason: str, reason_category=""):
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": ["Indica el motivo del rechazo."]})
    service_request = _lock(appointment)
    _check_status(service_request, (RequestStatus.PENDING,), "rechazar")
    appointment = _reload(appointment)
    change_status(
        service_request,
        actor,
        RequestStatus.REJECTED,
        reason,
        close=True,
        reason_category=reason_category,
    )
    notify(
        EventType.REQUEST_REJECTED,
        service_request.requester,
        _context(appointment, reason),
        service_request,
    )
    return appointment


# --- Facilitator (HU-15) -------------------------------------------------------------------


@transaction.atomic
def record_appointment(appointment: AdvisoryAppointment, actor, *, attended: bool, result=""):
    """Attendance and notes at the end (answer 1.1), once it has started.

    It can be corrected later; a no-show is only recorded and does not block new
    requests (decision 1). The quality rating is given by the requester (rate_appointment).
    """
    service_request = _lock(appointment)
    _check_status(service_request, (RequestStatus.APPROVED, RequestStatus.COMPLETED), "registrar")
    appointment = _reload(appointment)
    if timezone.now() < _aware(appointment.scheduled_date, appointment.start_time):
        raise ValidationError({"detail": [RECORD_TOO_EARLY_MESSAGE]})

    reason = "Asistió." if attended else "No asistió."
    if service_request.status == RequestStatus.APPROVED:
        change_status(service_request, actor, RequestStatus.COMPLETED, reason, close=True)
    else:
        note_change(service_request, actor, f"Registro corregido: {reason}")
    appointment.attended = attended
    appointment.result = result
    appointment.save(update_fields=["attended", "result", "updated_at"])
    return appointment


# --- Requester's rating (answer 1.1) -------------------------------------------------------


@transaction.atomic
def rate_appointment(appointment: AdvisoryAppointment, *, quality_rating: int, comment=""):
    """The requester rates the quality from 1 to 5, once, after the facilitator recorded
    that they attended."""
    service_request = _lock(appointment)
    _check_status(service_request, (RequestStatus.COMPLETED,), "calificar")
    appointment = _reload(appointment)
    if appointment.attended is not True:
        raise ValidationError({"detail": [NOT_ATTENDED_MESSAGE]})
    if appointment.quality_rating is not None:
        raise ValidationError({"detail": [ALREADY_RATED_MESSAGE]})
    appointment.quality_rating = quality_rating
    appointment.quality_comment = (comment or "").strip()
    appointment.save(update_fields=["quality_rating", "quality_comment", "updated_at"])
    note_change(service_request, service_request.requester, f"Calificada con {quality_rating}/5.")
    return appointment


# --- Automatic closing of appointments nobody recorded ---------------------------------

UNRECORDED_REASON = (
    "Finalizada automáticamente: la cita terminó y el facilitador no registró el resultado."
)


def close_unrecorded_appointments() -> tuple[int, int]:
    """Close the approved appointments that ended without a record.

    They become COMPLETED with `attended` still empty (unknown), not CANCELLED, so the
    facilitator can still record what really happened: record_appointment() accepts a
    completed appointment as a correction. No e-mail: nothing changes for the user.
    Running it again changes nothing. Returns (completed, failed).
    """
    now = timezone.localtime()
    ended = Q(scheduled_date__lt=now.date()) | Q(
        scheduled_date=now.date(), end_time__lte=now.time()
    )
    appointments = AdvisoryAppointment.objects.filter(
        ended, service_request__status=RequestStatus.APPROVED
    ).order_by("pk")
    closed, failed = close_each(appointments, _close_unrecorded_appointment)
    return closed[RequestStatus.COMPLETED], failed


@transaction.atomic
def _close_unrecorded_appointment(appointment: AdvisoryAppointment) -> str | None:
    service_request = _lock(appointment)
    if service_request.status != RequestStatus.APPROVED:
        return None  # recorded or cancelled while the job was running
    if _aware(appointment.scheduled_date, appointment.end_time) > timezone.now():
        return None
    change_status(service_request, None, RequestStatus.COMPLETED, UNRECORDED_REASON, close=True)
    return RequestStatus.COMPLETED
