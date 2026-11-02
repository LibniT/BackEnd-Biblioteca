"""Tablet loans: request, delivery, return and overdue loans (RF-22, RF-23, RF-24).

The status of a loan lives in its ServiceRequest (RF-08): APPROVED = reserved,
IN_PROGRESS = delivered, COMPLETED = returned, OVERDUE = delivered and past its due
time, CANCELLED = cancelled. Whether a tablet is lent out comes from its loans, not
from its operational status.
"""

import datetime
import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

from apps.core.models import RequestStatus, RequestType, ServiceRequest, User
from apps.core.services import change_status, close_each, open_request
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.system_config.business_days import is_business_day

from . import selectors
from .models import (
    DeviceCondition,
    IncidentType,
    LoanDelivery,
    LoanIncident,
    LoanReturn,
    OperationalStatus,
    Tablet,
    TabletLoan,
)

logger = logging.getLogger(__name__)

MANAGE_LOANS = "tablets.manage_loans"

INVALID_SLOT_MESSAGE = "Elige una de las franjas de préstamo ofrecidas."
PAST_SLOT_MESSAGE = "La franja elegida ya terminó."
CLOSED_DAY_MESSAGE = "La Biblioteca no presta tablets ese día."
NO_TABLETS_MESSAGE = "No hay tablets disponibles en esa franja. Elige otra."
NOT_RESERVED_MESSAGE = "Solo se puede entregar un préstamo reservado."
NO_REPLACEMENT_MESSAGE = (
    "La tablet asignada no está operativa y no hay otra libre en esa franja; cancela el "
    "préstamo o elige otra franja."
)
NOT_DELIVERED_MESSAGE = "Solo se puede recibir un préstamo entregado."
NO_TABLET_ASSIGNED_MESSAGE = "El préstamo no tiene una tablet asignada."
ALREADY_HAS_LOAN_MESSAGE = "Ya tienes un préstamo de tablet en esa franja."
NOT_CANCELLABLE_MESSAGE = "Solo se puede cancelar un préstamo reservado que aún no se entregó."
TOO_LATE_TO_CANCEL_MESSAGE = "Solo puedes cancelar el préstamo antes de que empiece la franja."
CANCEL_REASON_REQUIRED_MESSAGE = "Indica el motivo de la cancelación."
OWN_CANCEL_REASON = "Cancelado por el usuario."


class NoTabletAvailable(APIException):
    """Every tablet is taken in the requested block (HU-22, CA2)."""

    status_code = status.HTTP_409_CONFLICT
    default_code = "no_tablet_available"

    def __init__(self, next_slots: list[dict]):
        # Set directly: APIException would turn the counts of next_slots into strings.
        self.detail = {"detail": NO_TABLETS_MESSAGE, "next_slots": next_slots}


def _aware(day: datetime.date, time: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, time))


def _loan_context(loan: TabletLoan) -> dict:
    return {
        "tablet": loan.tablet.internal_code if loan.tablet_id else "sin asignar",
        "date": loan.reserved_date.strftime("%d/%m/%Y"),
        "start_time": loan.start_time.strftime("%H:%M"),
        "end_time": loan.due_time.strftime("%H:%M"),
        "due": f"{loan.due_date:%d/%m/%Y} {loan.due_time:%H:%M}",
    }


def request_loan(user, day: datetime.date, start_time: datetime.time) -> TabletLoan:
    """Reserve a free tablet for one loan block (HU-22, CA1).

    The due time is the end of the block. Raises ValidationError for a block that is
    not offered, already ended or on a closed day, and NoTabletAvailable (409, CA2)
    with the next free blocks when every tablet is taken. The caller checks that the
    user accepted the terms (CA3).
    """
    end_time = dict(selectors.loan_slots()).get(start_time)
    if end_time is None:
        raise ValidationError({"start_time": [INVALID_SLOT_MESSAGE]})
    if _aware(day, end_time) <= timezone.now():
        raise ValidationError({"date": [PAST_SLOT_MESSAGE]})
    if not is_business_day(day):
        raise ValidationError({"date": [CLOSED_DAY_MESSAGE]})

    loan = _reserve_tablet(user, day, start_time, end_time)
    if loan is None:
        # Built after the transaction, so the inventory lock is not held meanwhile.
        raise NoTabletAvailable(
            [
                {
                    "date": slot["date"].isoformat(),
                    "start": slot["start"].strftime("%H:%M"),
                    "end": slot["end"].strftime("%H:%M"),
                    "available": slot["available"],
                }
                for slot in selectors.next_free_slots(day, start_time)
            ]
        )
    return loan


@transaction.atomic
def _reserve_tablet(user, day, start_time, end_time) -> TabletLoan | None:
    """The loan with a free tablet, or None when every tablet is taken."""
    start = datetime.datetime.combine(day, start_time)
    end = datetime.datetime.combine(day, end_time)
    # Lock the operational tablets so two requests for the last one are served in turn.
    # shortcut: locks the whole inventory per request; fine for a few dozen tablets.
    tablets = list(
        Tablet.objects.select_for_update()
        .filter(operational_status=OperationalStatus.OPERATIONAL)
        .order_by("internal_code")
    )
    overlapping = selectors.overlapping_loans(start, end)
    if overlapping.filter(service_request__requester=user).exists():
        raise ValidationError({"start_time": [ALREADY_HAS_LOAN_MESSAGE]})
    busy = set(overlapping.values_list("tablet_id", flat=True))
    tablet = next((tablet for tablet in tablets if tablet.pk not in busy), None)
    if tablet is None:
        return None

    service_request = open_request(
        requester=user,
        request_type=RequestType.TABLET_LOAN,
        status=RequestStatus.APPROVED,
        actor=user,
        reason=f"Tablet {tablet.internal_code} reservada por el usuario.",
    )
    loan = TabletLoan.objects.create(
        service_request=service_request,
        tablet=tablet,
        reserved_date=day,
        start_time=start_time,
        due_date=day,
        due_time=end_time,
        conditions_accepted=True,
        conditions_accepted_at=timezone.now(),
    )
    notify(EventType.REQUEST_CREATED, user, _loan_context(loan), service_request)
    return loan


def _replace_tablet(loan: TabletLoan) -> None:
    """Give the loan another free operational tablet for its range, or raise 400.

    For a reserved loan whose tablet broke (or was never assigned) since the request.
    """
    start = datetime.datetime.combine(loan.reserved_date, loan.start_time)
    end = datetime.datetime.combine(loan.due_date, loan.due_time)
    tablets = list(
        Tablet.objects.select_for_update()
        .filter(operational_status=OperationalStatus.OPERATIONAL)
        .order_by("internal_code")
    )
    busy = set(
        selectors.overlapping_loans(start, end)
        .exclude(pk=loan.pk)
        .values_list("tablet_id", flat=True)
    )
    tablet = next((tablet for tablet in tablets if tablet.pk not in busy), None)
    if tablet is None:
        raise ValidationError({"detail": [NO_REPLACEMENT_MESSAGE]})
    loan.tablet = tablet
    loan.save(update_fields=["tablet", "updated_at"])


@transaction.atomic
def deliver_loan(loan: TabletLoan, actor, *, condition: str, accessories="", observations=""):
    """Hand the tablet over: only a reserved loan, and it becomes IN_PROGRESS (HU-23, CA1).

    If the assigned tablet is no longer operational, another free one is assigned.
    """
    service_request = ServiceRequest.objects.select_for_update().get(pk=loan.service_request_id)
    if service_request.status != RequestStatus.APPROVED:
        raise ValidationError({"detail": [NOT_RESERVED_MESSAGE]})
    if loan.tablet_id is None or loan.tablet.operational_status != OperationalStatus.OPERATIONAL:
        _replace_tablet(loan)

    LoanDelivery.objects.create(
        loan=loan,
        delivered_at=timezone.now(),
        device_condition=condition,
        accessories=accessories,
        observations=observations,
        responsible=actor,
    )
    change_status(service_request, actor, RequestStatus.IN_PROGRESS, "Tablet entregada.")
    return loan


@transaction.atomic
def return_loan(
    loan: TabletLoan,
    actor,
    *,
    condition: str,
    accessories="",
    observations="",
    damage_description="",
    missing_accessories="",
):
    """Receive the tablet and close the loan as COMPLETED (HU-23, CA2).

    A damaged tablet or missing accessories create a LoanIncident and a damaged tablet
    leaves the available pool (CA3). A late return keeps its minutes of delay and a
    LATE_RETURN incident (CA4).
    """
    service_request = ServiceRequest.objects.select_for_update().get(pk=loan.service_request_id)
    if service_request.status not in (RequestStatus.IN_PROGRESS, RequestStatus.OVERDUE):
        raise ValidationError({"detail": [NOT_DELIVERED_MESSAGE]})
    if loan.tablet_id is None:
        raise ValidationError({"detail": [NO_TABLET_ASSIGNED_MESSAGE]})

    now = timezone.now()
    late_minutes = max(0, int((now - _aware(loan.due_date, loan.due_time)).total_seconds() // 60))
    LoanReturn.objects.create(
        loan=loan,
        returned_at=now,
        device_condition=condition,
        accessories=accessories,
        observations=observations,
        is_late=late_minutes > 0,
        late_minutes=late_minutes,
        responsible=actor,
    )
    incidents = []
    if condition == DeviceCondition.DAMAGED:
        incidents.append((IncidentType.DAMAGE, damage_description))
        loan.tablet.operational_status = OperationalStatus.DAMAGED
        loan.tablet.save(update_fields=["operational_status", "updated_at"])
    if missing_accessories.strip():
        incidents.append((IncidentType.MISSING_ACCESSORY, missing_accessories))
    if late_minutes:
        incidents.append(
            (IncidentType.LATE_RETURN, f"Devuelta con {late_minutes} minutos de retraso.")
        )
    LoanIncident.objects.bulk_create(
        LoanIncident(loan=loan, incident_type=kind, description=text.strip(), reported_by=actor)
        for kind, text in incidents
    )
    change_status(service_request, actor, RequestStatus.COMPLETED, "Tablet devuelta.", close=True)
    return loan


@transaction.atomic
def cancel_loan(loan: TabletLoan, actor, reason: str = "", *, by_requester: bool) -> TabletLoan:
    """Cancel a reserved loan (APPROVED, not delivered); its tablet is free again.

    The requester (`by_requester`) cancels before the block starts, with an optional
    reason. The loans staff cancel at any time with a mandatory reason, which also
    closes loans nobody picked up. The caller checked who may act on `loan`.
    """
    reason = (reason or "").strip()
    if not by_requester and not reason:
        raise ValidationError({"reason": [CANCEL_REASON_REQUIRED_MESSAGE]})
    service_request = (
        ServiceRequest.objects.select_for_update()
        .select_related("requester")
        .get(pk=loan.service_request_id)
    )
    if service_request.status != RequestStatus.APPROVED:
        raise ValidationError({"detail": [NOT_CANCELLABLE_MESSAGE]})
    if by_requester and _aware(loan.reserved_date, loan.start_time) <= timezone.now():
        raise ValidationError({"detail": [TOO_LATE_TO_CANCEL_MESSAGE]})

    reason = reason or OWN_CANCEL_REASON
    change_status(service_request, actor, RequestStatus.CANCELLED, reason, close=True)
    notify(
        EventType.REQUEST_CANCELLED,
        service_request.requester,
        {**_loan_context(loan), "reason": reason},
        service_request,
    )
    loan.service_request = service_request
    return loan


def loan_staff() -> list[User]:
    """Active users whose active roles grant tablets.manage_loans (HU-24, CA2)."""
    return list(
        User.objects.filter(
            is_active=True,
            user_roles__role__is_active=True,
            user_roles__role__role_permissions__permission__code=MANAGE_LOANS,
        ).distinct()
    )


def check_overdue_loans() -> tuple[int, int]:
    """Mark delivered loans past their due time as OVERDUE and alert (HU-24, CA1-CA3).

    Each loan gets an OVERDUE incident, an e-mail to the user and one to each loans
    staff member, once: an OVERDUE loan is not picked again. A loan that fails is
    rolled back and logged, and the others go on. Returns (marked, failed).
    """
    now = timezone.localtime()
    due = Q(due_date__lt=now.date()) | Q(due_date=now.date(), due_time__lte=now.time())
    loans = TabletLoan.objects.filter(
        due, service_request__status=RequestStatus.IN_PROGRESS, overdue_notified_at=None
    ).select_related("tablet", "service_request__requester")
    if not loans.exists():
        return 0, 0
    staff = loan_staff()
    if not staff:
        logger.error("No active user has %s: overdue loans alert nobody on staff", MANAGE_LOANS)
    marked = failed = 0
    for loan in loans:
        try:
            if _mark_overdue(loan, staff):
                marked += 1
        except Exception:
            logger.exception("Could not mark tablet loan %s as overdue", loan.pk)
            failed += 1
    return marked, failed


@transaction.atomic
def _mark_overdue(loan: TabletLoan, staff: list[User]) -> bool:
    service_request = ServiceRequest.objects.select_for_update().get(pk=loan.service_request_id)
    if service_request.status != RequestStatus.IN_PROGRESS:
        return False  # returned while the command was running
    change_status(service_request, None, RequestStatus.OVERDUE, "Préstamo vencido.")
    LoanIncident.objects.create(
        loan=loan,
        incident_type=IncidentType.OVERDUE,
        description=f"No se devolvió antes de {loan.due_date:%d/%m/%Y} {loan.due_time:%H:%M}.",
    )
    requester = service_request.requester
    context = _loan_context(loan)
    if notify(EventType.LOAN_OVERDUE_USER, requester, context, service_request):
        loan.overdue_notified_at = timezone.now()
        loan.save(update_fields=["overdue_notified_at", "updated_at"])
    else:
        logger.error("Overdue alert for tablet loan %s was not queued", loan.pk)
    staff_context = {
        **context,
        "requester_name": requester.get_full_name(),
        "requester_email": requester.email,
    }
    for member in staff:
        notify(EventType.LOAN_OVERDUE_STAFF, member, staff_context, service_request)
    return True


# --- Automatic closing of loans nobody picked up ---------------------------------------

NOT_PICKED_UP_REASON = "Cancelado automáticamente: la tablet no se recogió en su franja."


def close_unclaimed_loans() -> tuple[int, int]:
    """Cancel the reserved loans whose block ended without a delivery, and tell the user.

    The tablet was already free for others after its block (overlapping_loans only
    counts a reserved loan inside its range); this closes the request so it stops
    showing as reserved. Running it again changes nothing. Returns (cancelled, failed).
    """
    now = timezone.localtime()
    ended = Q(due_date__lt=now.date()) | Q(due_date=now.date(), due_time__lte=now.time())
    loans = (
        TabletLoan.objects.filter(ended, service_request__status=RequestStatus.APPROVED)
        .select_related("tablet")
        .order_by("pk")
    )
    closed, failed = close_each(loans, _close_unclaimed_loan)
    return closed[RequestStatus.CANCELLED], failed


@transaction.atomic
def _close_unclaimed_loan(loan: TabletLoan) -> str | None:
    service_request = (
        ServiceRequest.objects.select_for_update()
        .select_related("requester")
        .get(pk=loan.service_request_id)
    )
    if service_request.status != RequestStatus.APPROVED:
        return None  # delivered or cancelled while the job was running
    if _aware(loan.due_date, loan.due_time) > timezone.now():
        return None
    change_status(service_request, None, RequestStatus.CANCELLED, NOT_PICKED_UP_REASON, close=True)
    notify(
        EventType.REQUEST_CANCELLED,
        service_request.requester,
        {**_loan_context(loan), "reason": NOT_PICKED_UP_REASON},
        service_request,
    )
    return RequestStatus.CANCELLED
