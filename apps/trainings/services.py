"""Training requests (RF-10 / HU-10) and their management (RF-12 / HU-12)."""

import datetime

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.core.models import ReasonCategory, RequestStatus, RequestType, ServiceRequest, User
from apps.core.services import change_status, note_change, open_request
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.system_config.business_days import (
    cancel_error,
    is_business_day,
    is_within_attention_hours,
    next_business_day,
)

from .models import TrainingRequest


@transaction.atomic
def create_training_request(*, requester: User, data: dict) -> TrainingRequest:
    """Register the request as PENDING, notify the requester and record its use (HU-10, CA1)."""
    service_request = open_request(
        requester=requester,
        request_type=RequestType.TRAINING,
        status=RequestStatus.PENDING,
        actor=requester,
        reason="Solicitud creada por el usuario.",
    )
    training = TrainingRequest.objects.create(service_request=service_request, **data)
    notify(
        EventType.REQUEST_CREATED,
        requester,
        {
            "training_line": training.training_line.name,
            "desired_date": training.desired_date.strftime("%d/%m/%Y"),
            "desired_time": training.desired_time.strftime("%H:%M"),
        },
        service_request,
    )
    return training


# --- Management of training requests (RF-12 / HU-12) ------------------------------------

MANAGE_REQUESTS = "trainings.manage_requests"

APPROVE = "approve"
REJECT = "reject"
PROPOSE_DATE = "propose_date"
ACCEPT_DATE = "accept_date"
DECLINE_DATE = "decline_date"
ASSIGN = "assign"
CLOSE = "close"
CANCEL = "cancel"
CANCEL_OWN = "cancel_own"

# action: (statuses it starts from, status it leads to; None keeps the current one)
TRANSITIONS = {
    APPROVE: ({RequestStatus.PENDING}, RequestStatus.APPROVED),
    REJECT: ({RequestStatus.PENDING, RequestStatus.RESCHEDULE_PROPOSED}, RequestStatus.REJECTED),
    PROPOSE_DATE: ({RequestStatus.PENDING}, RequestStatus.RESCHEDULE_PROPOSED),
    ACCEPT_DATE: ({RequestStatus.RESCHEDULE_PROPOSED}, RequestStatus.APPROVED),
    DECLINE_DATE: ({RequestStatus.RESCHEDULE_PROPOSED}, RequestStatus.PENDING),
    ASSIGN: ({RequestStatus.PENDING, RequestStatus.APPROVED}, None),
    CLOSE: ({RequestStatus.APPROVED}, RequestStatus.COMPLETED),
    CANCEL: (
        {RequestStatus.PENDING, RequestStatus.RESCHEDULE_PROPOSED, RequestStatus.APPROVED},
        RequestStatus.CANCELLED,
    ),
}
# The requester cancels like the staff, but only until the deadline (table 2.5).
TRANSITIONS[CANCEL_OWN] = TRANSITIONS[CANCEL]
FINAL_STATUSES = {RequestStatus.REJECTED, RequestStatus.COMPLETED, RequestStatus.CANCELLED}
# Only the requester answers a proposed date (CA4).
REQUESTER_ACTIONS = {ACCEPT_DATE, DECLINE_DATE, CANCEL_OWN}
EVENTS = {
    APPROVE: EventType.REQUEST_APPROVED,
    REJECT: EventType.REQUEST_REJECTED,
    PROPOSE_DATE: EventType.RESCHEDULE_PROPOSED,
    ACCEPT_DATE: EventType.REQUEST_APPROVED,
    CLOSE: EventType.REQUEST_COMPLETED,
    CANCEL: EventType.REQUEST_CANCELLED,
    CANCEL_OWN: EventType.REQUEST_CANCELLED,
}
ACTION_NAMES = {
    APPROVE: "aprobar",
    REJECT: "rechazar",
    PROPOSE_DATE: "proponer otra fecha para",
    ACCEPT_DATE: "aceptar la fecha de",
    DECLINE_DATE: "rechazar la fecha de",
    ASSIGN: "asignar responsable a",
    CLOSE: "cerrar",
    CANCEL: "cancelar",
    CANCEL_OWN: "cancelar",
}


class InvalidTransition(APIException):
    """The action is not allowed from the request's current status (409)."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "La solicitud no permite esa acción en su estado actual."
    default_code = "invalid_transition"


@transaction.atomic
def transition(training: TrainingRequest, action: str, actor: User, **data) -> TrainingRequest:
    """Apply `action` to the training request and leave its trace (HU-12).

    The request row is locked, so two people deciding at once are served one after
    the other and the second one sees the new status (409). Each action records a
    history row, e-mails the requester when they must know, and refreshes the usage
    record.
    """
    if action not in TRANSITIONS:
        raise ValueError(f"Unknown training action: {action}")
    service_request = (
        ServiceRequest.objects.select_for_update()
        .select_related("requester")
        .get(pk=training.service_request_id)
    )
    training = TrainingRequest.objects.select_related("training_line", "responsible").get(
        pk=training.pk
    )
    if action in REQUESTER_ACTIONS and actor.pk != service_request.requester_id:
        raise NotFound()

    sources, target = TRANSITIONS[action]
    if service_request.status not in sources:
        raise InvalidTransition(
            f"No se puede {ACTION_NAMES[action]} una solicitud en estado "
            f"{service_request.get_status_display().lower()}."
        )

    reason = _APPLY[action](training, data)
    training.save()
    new_status = target or service_request.status
    # Only the reject and cancel serializers send a category; the requester's is fixed.
    category = data.get("reason_category", "")
    if action == CANCEL_OWN:
        category = ReasonCategory.CANCELLED_BY_USER
    change_status(
        service_request,
        actor,
        new_status,
        reason,
        close=new_status in FINAL_STATUSES,
        reason_category=category,
    )
    if action in EVENTS:
        notify(
            EVENTS[action], service_request.requester, _context(training, reason), service_request
        )
    return training


def _optional_note(data: dict) -> str:
    return (data.get("reason") or "").strip()


def _required_reason(data: dict, message: str) -> str:
    reason = _optional_note(data)
    if not reason:
        raise ValidationError({"reason": [message]})
    return reason


def _approve(training, data) -> str:
    return _optional_note(data) or "Solicitud aprobada."


def _reject(training, data) -> str:
    return _required_reason(data, "Indica el motivo del rechazo.")


def _cancel(training, data) -> str:
    return _required_reason(data, "Indica el motivo de la cancelación.")


def _cancel_own(training, data) -> str:
    """The deadline binds an approved training; a request not approved yet can always be
    withdrawn."""
    start = timezone.make_aware(
        datetime.datetime.combine(training.desired_date, training.desired_time)
    )
    approved = training.service_request.status == RequestStatus.APPROVED
    if approved and (message := cancel_error(start)):
        raise ValidationError({"detail": [message]})
    return _cancel(training, data)


def _propose_date(training, data) -> str:
    day, time = data["proposed_date"], data["proposed_time"]
    if day < timezone.localdate():
        raise ValidationError({"proposed_date": ["La fecha propuesta ya pasó."]})
    if not is_business_day(day):
        message = f"El {day:%d/%m/%Y} no es un día hábil."
        suggestion = next_business_day(day)
        if suggestion is not None:
            message += f" Fecha sugerida: {suggestion:%d/%m/%Y}."
        raise ValidationError({"proposed_date": [message]})
    if not is_within_attention_hours(day, time):
        raise ValidationError(
            {"proposed_time": ["La hora está fuera del horario de atención de la Biblioteca."]}
        )
    training.proposed_date, training.proposed_time = day, time
    training.proposal_accepted = None
    note = _optional_note(data)
    return f"Nueva fecha propuesta: {day:%d/%m/%Y} {time:%H:%M}." + (f" {note}" if note else "")


def _accept_date(training, data) -> str:
    training.desired_date, training.desired_time = training.proposed_date, training.proposed_time
    training.proposal_accepted = True
    return "El usuario aceptó la nueva fecha."


def _decline_date(training, data) -> str:
    training.proposal_accepted = False
    return "El usuario no aceptó la nueva fecha."


def _check_responsible(user) -> None:
    if user is None or not user.is_active or not user.has_perm(MANAGE_REQUESTS):
        raise ValidationError(
            {"responsible": ["El responsable debe ser personal autorizado de capacitaciones."]}
        )


def _assign(training, data) -> str:
    responsible = data.get("responsible")
    _check_responsible(responsible)
    training.responsible = responsible
    return f"Responsable asignado: {responsible.get_full_name()}."


def _close(training, data) -> str:
    if data.get("responsible") is not None:
        _check_responsible(data["responsible"])
        training.responsible = data["responsible"]
    if training.responsible is None:
        raise ValidationError({"responsible": ["Asigna un responsable antes de cerrar."]})
    result = (data.get("result") or "").strip()
    if not result:
        raise ValidationError({"result": ["Registra el resultado de la capacitación."]})
    participants = data.get("actual_participants")
    if participants is None or participants < 0:
        raise ValidationError({"actual_participants": ["Indica cuántas personas participaron."]})
    training.result = result
    training.actual_participants = participants
    training.held_at = data.get("held_at") or timezone.now()
    return "Capacitación realizada y cerrada."


_APPLY = {
    APPROVE: _approve,
    REJECT: _reject,
    PROPOSE_DATE: _propose_date,
    ACCEPT_DATE: _accept_date,
    DECLINE_DATE: _decline_date,
    ASSIGN: _assign,
    CLOSE: _close,
    CANCEL: _cancel,
    CANCEL_OWN: _cancel_own,
}


def _context(training: TrainingRequest, reason: str) -> dict:
    return {
        "training_line": training.training_line.name,
        "desired_date": training.desired_date.strftime("%d/%m/%Y"),
        "desired_time": training.desired_time.strftime("%H:%M"),
        "proposed_date": f"{training.proposed_date:%d/%m/%Y}" if training.proposed_date else "",
        "proposed_time": f"{training.proposed_time:%H:%M}" if training.proposed_time else "",
        "reason": reason,
        "result": training.result,
    }


ALREADY_RATED_MESSAGE = "Ya calificaste esta capacitación."


@transaction.atomic
def rate_training(training: TrainingRequest, *, quality_rating: int, comment="") -> TrainingRequest:
    """The requester rates the training from 1 to 5, once, after the staff closed it."""
    service_request = ServiceRequest.objects.select_for_update().get(pk=training.service_request_id)
    if service_request.status != RequestStatus.COMPLETED:
        raise InvalidTransition("Solo se califica una capacitación que ya terminó.")
    training = TrainingRequest.objects.get(pk=training.pk)
    if training.quality_rating is not None:
        raise ValidationError({"detail": [ALREADY_RATED_MESSAGE]})
    training.quality_rating = quality_rating
    training.quality_comment = (comment or "").strip()
    training.save(update_fields=["quality_rating", "quality_comment", "updated_at"])
    note_change(service_request, service_request.requester, f"Calificada con {quality_rating}/5.")
    return training
