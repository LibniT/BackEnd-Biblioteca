"""Tablet loans: request, delivery, return and overdue loans (RF-22, RF-23, RF-24).

The status of a loan lives in its ServiceRequest (RF-08): APPROVED = reserved,
IN_PROGRESS = delivered, COMPLETED = returned, OVERDUE = delivered and past its due
time, CANCELLED = cancelled. Whether a tablet is lent out comes from its loans, not
from its operational status.
"""

import datetime
import hashlib
import json
import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

from apps.core.models import ReasonCategory, RequestStatus, RequestType, ServiceRequest, User
from apps.core.services import change_status, close_each, open_request
from apps.notifications.models import EventType
from apps.notifications.services import notify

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

PAST_START_MESSAGE = "La hora de inicio ya pasó."
TOO_FAR_MESSAGE = "Solo se puede apartar con hasta {days} días de anticipación."
TOO_LONG_MESSAGE = "Un préstamo dura máximo {hours} horas."
OUT_OF_HOURS_MESSAGE = "El préstamo debe empezar y terminar dentro del horario de la Biblioteca."
CLOSED_DAY_MESSAGE = "La Biblioteca no presta tablets ese día."
NO_TABLETS_MESSAGE = "No hay tablets disponibles en ese horario. Elige otro."
NOT_RESERVED_MESSAGE = "Solo se puede entregar un préstamo reservado."
NOT_OPERATIONAL_MESSAGE = "Esa tablet no está operativa."
TABLET_OUT_MESSAGE = "Esa tablet está prestada en este momento."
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
        "tablet": loan.tablet.internal_code if loan.tablet_id else "se asigna al entregarla",
        "date": loan.reserved_date.strftime("%d/%m/%Y"),
        "start_time": loan.start_time.strftime("%H:%M"),
        "end_time": loan.due_time.strftime("%H:%M"),
        "due": f"{loan.due_date:%d/%m/%Y} {loan.due_time:%H:%M}",
    }


def request_loan(
    user, day: datetime.date, start_time: datetime.time, hours=None, requester_data=None
) -> TabletLoan:
    """Reserve a place for a loan of `hours` (3 by default, 4 at most; answer 1.8).

    It is reserved at once if a tablet is free; the specific tablet is assigned when it is
    handed over (decision 8). Raises ValidationError for a past start, a day too far
    ahead, a closed day or hours outside the opening hours, and NoTabletAvailable (409,
    CA2) with the next free start times when every tablet is taken. The caller checks
    that the user accepted the terms (CA3).
    """
    hours = hours or selectors.loan_hours()
    maximum = selectors.max_loan_hours()
    if hours > maximum:
        raise ValidationError({"hours": [TOO_LONG_MESSAGE.format(hours=maximum)]})
    start_time = start_time.replace(second=0, microsecond=0)
    start = datetime.datetime.combine(day, start_time)
    end = start + datetime.timedelta(hours=hours)
    now = timezone.localtime().replace(tzinfo=None, second=0, microsecond=0)
    if start < now:
        raise ValidationError({"start_time": [PAST_START_MESSAGE]})
    days = selectors.max_days_ahead()
    if day > timezone.localdate() + datetime.timedelta(days=days):
        raise ValidationError({"date": [TOO_FAR_MESSAGE.format(days=days)]})
    ranges = selectors.opening_ranges(day)
    if not ranges:
        raise ValidationError({"date": [CLOSED_DAY_MESSAGE]})
    if end.date() != day or not any(
        opening <= start_time and end.time() <= closing for opening, closing in ranges
    ):
        raise ValidationError({"start_time": [OUT_OF_HOURS_MESSAGE]})

    loan = _reserve(user, start, end, requester_data or {})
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
                for slot in selectors.next_free_slots(day, start_time, hours)
            ]
        )
    return loan


@transaction.atomic
def _reserve(
    user, start: datetime.datetime, end: datetime.datetime, requester_data: dict
) -> TabletLoan | None:
    """The reserved loan, or None when every tablet is taken in that range."""
    # Lock the operational tablets so two requests for the last one are served in turn.
    # shortcut: locks the whole inventory per request; fine for a few dozen tablets.
    list(
        Tablet.objects.select_for_update().filter(operational_status=OperationalStatus.OPERATIONAL)
    )
    if selectors.overlapping_loans(start, end).filter(service_request__requester=user).exists():
        raise ValidationError({"start_time": [ALREADY_HAS_LOAN_MESSAGE]})
    if not selectors.free_count(start, end):
        return None

    service_request = open_request(
        requester=user,
        request_type=RequestType.TABLET_LOAN,
        status=RequestStatus.APPROVED,
        actor=user,
        reason="Tablet apartada por el usuario; se asigna al entregarla.",
    )
    loan = TabletLoan.objects.create(
        service_request=service_request,
        reserved_date=start.date(),
        start_time=start.time(),
        due_date=end.date(),
        due_time=end.time(),
        conditions_accepted=True,
        conditions_accepted_at=timezone.now(),
        **requester_data,
    )
    notify(EventType.REQUEST_CREATED, user, _loan_context(loan), service_request)
    return loan


def _check_free(tablet: Tablet, loan: TabletLoan) -> None:
    """The scanned tablet must be operational and not out on another loan."""
    if tablet.operational_status != OperationalStatus.OPERATIONAL:
        raise ValidationError({"tablet": [NOT_OPERATIONAL_MESSAGE]})
    out = TabletLoan.objects.filter(
        tablet=tablet,
        service_request__status__in=(RequestStatus.IN_PROGRESS, RequestStatus.OVERDUE),
    ).exclude(pk=loan.pk)
    if out.exists():
        raise ValidationError({"tablet": [TABLET_OUT_MESSAGE]})


@transaction.atomic
def deliver_loan(
    loan: TabletLoan,
    actor,
    *,
    tablet: Tablet,
    condition: str,
    accessories="",
    observations="",
    format_condition="",
    signature=None,
):
    """Hand over `tablet` (scanned by its internal code): only a reserved loan, and it
    becomes IN_PROGRESS (HU-23, CA1). The tablet is assigned here (decision 8)."""
    service_request = ServiceRequest.objects.select_for_update().get(pk=loan.service_request_id)
    if service_request.status != RequestStatus.APPROVED:
        raise ValidationError({"detail": [NOT_RESERVED_MESSAGE]})
    tablet = Tablet.objects.select_for_update().get(pk=tablet.pk)
    _check_free(tablet, loan)
    loan.tablet = tablet
    loan.save(update_fields=["tablet", "updated_at"])

    LoanDelivery.objects.create(
        loan=loan,
        delivered_at=timezone.now(),
        device_condition=condition,
        format_condition=format_condition,
        accessories=accessories,
        observations=observations,
        signature=signature,
        responsible_signature=actor.signature,
        responsible=actor,
    )
    reason = f"Tablet {tablet.internal_code} entregada."
    change_status(service_request, actor, RequestStatus.IN_PROGRESS, reason)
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
    returned = LoanReturn.objects.create(
        loan=loan,
        returned_at=now,
        device_condition=condition,
        accessories=accessories,
        observations=observations,
        is_late=late_minutes > 0,
        late_minutes=late_minutes,
        responsible_signature=actor.signature,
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
    loan.receipt_code = receipt_code(loan, returned)
    loan.save(update_fields=["receipt_code", "updated_at"])
    return loan


def receipt_code(loan: TabletLoan, returned: LoanReturn) -> str:
    """SHA-256 of the data printed on the loan receipt, to check a PDF from the server."""
    requester = loan.service_request.requester
    # The missing reverse one-to-one raises an AttributeError subclass: getattr gives None.
    delivery = getattr(loan, "delivery", None)
    data = {
        "loan": loan.pk,
        "requester": requester.institutional_id,
        "requester_name": requester.get_full_name(),
        "tablet": loan.tablet.internal_code,
        "serial": loan.tablet.serial,
        "reserved": f"{loan.reserved_date} {loan.start_time:%H:%M}",
        "due": f"{loan.due_date} {loan.due_time:%H:%M}",
        "conditions_accepted_at": loan.conditions_accepted_at.isoformat()
        if loan.conditions_accepted_at
        else None,
        "delivered_at": delivery.delivered_at.isoformat() if delivery else None,
        "delivered_by": delivery.responsible.email if delivery else None,
        "signature": delivery.signature if delivery else None,
        "returned_at": returned.returned_at.isoformat(),
        "received_by": returned.responsible.email,
    }
    # Only when there is one, so the code of a receipt without them stays as before 2.2.0.
    if delivery and delivery.responsible_signature:
        data["delivered_by_signature"] = delivery.responsible_signature
    if returned.responsible_signature:
        data["received_by_signature"] = returned.responsible_signature
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@transaction.atomic
def cancel_loan(
    loan: TabletLoan, actor, reason: str = "", *, by_requester: bool, reason_category: str = ""
) -> TabletLoan:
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

NOT_PICKED_UP_REASON = "Cancelado automáticamente: la tablet no se recogió en el tiempo de espera."


def close_unclaimed_loans() -> tuple[int, int]:
    """Cancel the reserved loans nobody picked up within `tablet-pickup-minutes` (1 hour
    by default) after their start, and tell the user. Their place is free again for
    others. Running it again changes nothing. Returns (cancelled, failed).
    """
    late = timezone.localtime() - datetime.timedelta(minutes=selectors.pickup_minutes())
    started = Q(reserved_date__lt=late.date()) | Q(
        reserved_date=late.date(), start_time__lte=late.time()
    )
    loans = (
        TabletLoan.objects.filter(started, service_request__status=RequestStatus.APPROVED)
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
    deadline = _aware(loan.reserved_date, loan.start_time) + datetime.timedelta(
        minutes=selectors.pickup_minutes()
    )
    if deadline > timezone.now():
        return None
    change_status(
        service_request,
        None,
        RequestStatus.CANCELLED,
        NOT_PICKED_UP_REASON,
        close=True,
        reason_category=ReasonCategory.NOT_PICKED_UP,
    )
    notify(
        EventType.REQUEST_CANCELLED,
        service_request.requester,
        {**_loan_context(loan), "reason": NOT_PICKED_UP_REASON},
        service_request,
    )
    return RequestStatus.CANCELLED
