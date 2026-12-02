"""Conflict detection, creation and cancellation of space reservations (RF-18 / RF-19)."""

import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.models import ReasonCategory, RequestStatus, RequestType, ServiceRequest, UserType
from apps.core.services import change_status, close_each, note_change, open_request
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.spaces.availability import ACTIVE_REQUEST_STATUSES, _merge, get_availability
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceStatus
from apps.spaces.selectors import affected_reservations
from apps.system_config.business_days import cancel_error, notice_error

# Who can request a space (answer 1.3): coordinators, directors and deans are one of these.
RESERVING_USER_TYPES = (UserType.TEACHER, UserType.ADMINISTRATIVE)


def find_conflicts(space, start_dt, end_dt, exclude_id=None):
    """Detect overlap conflicts for a proposed reservation.

    Checks active reservations through ServiceRequest status (no local status
    field) and institutional blockages (SpaceBlock).
    """
    conflicts = {
        "conflict": False,
        "reservations": [],
        "blocks": [],
    }

    # --- Active reservations (via ServiceRequest status) ---
    # They must share the same calendar day and overlap in time.
    target_date = start_dt.date()
    # Overlap for same-day intervals:
    # existing.start < target_end AND existing.end > target_start
    reservation_qs = SpaceReservation.objects.filter(
        space=space,
        date=target_date,
        start_time__lt=end_dt.time(),
        end_time__gt=start_dt.time(),
        service_request__status__in=ACTIVE_REQUEST_STATUSES,
    )
    if exclude_id is not None:
        reservation_qs = reservation_qs.exclude(id=exclude_id)

    conflicts["reservations"] = list(reservation_qs)

    # --- Institutional blockages (date + optional time overlap) ---
    # Block applies when its date range covers the target date
    # and, if it has times, those overlap with the target interval.
    block_qs = SpaceBlock.objects.filter(
        space=space,
        cancelled_at__isnull=True,
        start_date__lte=target_date,
        end_date__gte=target_date,
    )
    # For blocks with explicit times, enforce interval overlap.
    # We split the check for code clarity; blocks covering full days
    # always conflict when they overlap the target day.
    overlapping_blocks = []
    for block in block_qs:
        if block.start_time is not None and block.end_time is not None:
            # Block has explicit hours; overlap requires time intersection.
            if block.start_time < end_dt.time() and block.end_time > start_dt.time():
                overlapping_blocks.append(block)
        else:
            # Full-day block; conflicts with any interval on that day.
            overlapping_blocks.append(block)

    conflicts["blocks"] = overlapping_blocks

    conflicts["conflict"] = bool(conflicts["reservations"] or conflicts["blocks"])
    return conflicts


def validate_reservation(
    space: Space,
    date: datetime.date,
    start_time: datetime.time,
    end_time: datetime.time,
    exclude_id: int | None = None,
) -> dict:
    """
    Valida la disponibilidad de un espacio para una fecha y hora dadas. Si hay conflicto de
    horario, retorna los detalles y hasta 3 alternativas. La capacidad es solo una
    referencia: no limita la reserva (tabla 2.3; si hace falta, se agregan sillas).
    """
    if space.status != SpaceStatus.ACTIVE:
        return {
            "valid": False,
            "error_code": "SPACE_INACTIVE",
            "message": "El espacio no está disponible.",
        }
    now = timezone.localtime()
    if date < now.date() or (date == now.date() and start_time <= now.time()):
        return {
            "valid": False,
            "error_code": "PAST_DATE",
            "message": "No se pueden reservar fechas u horas que ya pasaron.",
        }
    day_availability = get_availability(space, date, date)[0]
    if not day_availability.is_open:
        return {
            "valid": False,
            "error_code": "OUT_OF_SCHEDULE",
            "message": "El espacio no está disponible en esa fecha.",
        }
    # 1. Detectar conflictos con reservas existentes
    start_dt = datetime.datetime.combine(date, start_time)
    end_dt = datetime.datetime.combine(date, end_time)
    conflict_data = find_conflicts(space, start_dt, end_dt, exclude_id=exclude_id)
    if conflict_data["conflict"]:
        # Si hay conflicto, obtener la disponibilidad del día para sugerir alternativas
        alternative_slots = []
        if day_availability.slots:
            requested_duration = end_dt - start_dt
            for slot in day_availability.slots:
                if slot.state == "available":
                    slot_start = datetime.datetime.combine(date, slot.start)
                    slot_end = datetime.datetime.combine(date, slot.end)
                    slot_duration = slot_end - slot_start
                    if slot_duration >= requested_duration:
                        alternative_slots.append(
                            {
                                "start_time": slot.start.strftime("%H:%M"),
                                "end_time": slot.end.strftime("%H:%M"),
                            }
                        )
                if len(alternative_slots) >= 3:
                    break
        return {
            "valid": False,
            "error_code": "SCHEDULE_CONFLICT",
            "message": (
                "El horario seleccionado presenta un conflicto con una reserva o bloqueo existente."
            ),
            "conflicts": conflict_data,
            "alternative_slots": alternative_slots,
        }

    # 2. The request must fit the opening hours. Pieces of any state count: conflicts were
    # checked above, and the excluded reservation still shows as "reserved" here.
    open_ranges = _merge((slot.start, slot.end) for slot in day_availability.slots)
    if not any(start <= start_time and end_time <= end for start, end in open_ranges):
        return {
            "valid": False,
            "error_code": "OUT_OF_SCHEDULE",
            "message": "La reserva está fuera del horario de atención.",
        }

    return {
        "valid": True,
    }


def _lock_spaces(*spaces: Space) -> dict[int, Space]:
    """Lock the rows of `spaces` and return them read again, by pk. Call it inside
    transaction.atomic().

    Whoever books, moves a reservation into or blocks a space locks it first, so two of
    those operations on the same space run one after the other: the second one checks
    conflicts with what the first one already saved. Rows are locked in pk order so two
    operations that lock the same spaces cannot deadlock.
    """
    ids = sorted({space.pk for space in spaces})
    return {
        space.pk: space
        for space in Space.objects.select_for_update().filter(pk__in=ids).order_by("pk")
    }


@transaction.atomic
def create_space_reservation(
    user,
    space: Space,
    date: datetime.date,
    start_time: datetime.time,
    end_time: datetime.time,
    estimated_attendees: int,
    exclude_id: int | None = None,
    purpose: str = "",
    additional_requirements: str = "",
    created_by=None,
    details: dict | None = None,
) -> dict:
    """Crea una nueva reserva de espacio y valida quién la pide y la disponibilidad.

    `created_by` es el personal que la registra en nombre de `user` (HU-19); sin él,
    la crea el propio usuario (HU-18) y debe respetar la anticipación mínima.
    `details` son los recursos de apoyo y los datos del solicitante del formulario.

    Los estudiantes no reservan espacios (respuesta 1.3). La reserva siempre queda
    Pendiente: la aprueba el gestor de espacios (decisión 3).

    El espacio queda bloqueado hasta el final de la transacción: dos solicitudes
    simultáneas para la misma franja no pueden quedar ambas registradas.
    """
    if user.user_type not in RESERVING_USER_TYPES:
        return {
            "valid": False,
            "error_code": "USER_TYPE_NOT_ALLOWED",
            "message": "Los espacios los reservan docentes y administrativos, no estudiantes.",
        }
    # Before the conflicts, which matter less; a past date keeps its own PAST_DATE error.
    if created_by is None and date >= timezone.localdate() and (message := notice_error(date)):
        return {"valid": False, "error_code": "TOO_SOON", "message": message}
    space = _lock_spaces(space)[space.pk]
    validation = validate_reservation(
        space=space,
        date=date,
        start_time=start_time,
        end_time=end_time,
        exclude_id=exclude_id,
    )
    if not validation["valid"]:
        return validation

    reason = (
        "Solicitud creada por el personal en nombre del usuario."
        if created_by
        else "Solicitud creada por el usuario."
    )
    service_request = open_request(
        requester=user,
        request_type=RequestType.SPACE_RESERVATION,
        status=RequestStatus.PENDING,
        actor=created_by or user,
        reason=reason,
        created_by=created_by,
    )
    reservation = SpaceReservation.objects.create(
        space=space,
        date=date,
        start_time=start_time,
        end_time=end_time,
        purpose=purpose,
        additional_requirements=additional_requirements,
        estimated_attendees=estimated_attendees,
        service_request=service_request,
        **(details or {}),
    )
    notify(
        EventType.REQUEST_CREATED,
        user,
        _reservation_context(reservation, attendees=estimated_attendees),
        service_request,
    )

    return {
        "valid": True,
        "reservation": reservation,
        "service_request": service_request,
    }


# Statuses a reservation can be cancelled from (HU-19 / HU-20).
CANCELLABLE_STATUSES = (
    RequestStatus.PENDING,
    RequestStatus.APPROVED,
    RequestStatus.IN_PROGRESS,
    RequestStatus.RESCHEDULE_PROPOSED,
)
REASON_REQUIRED_MESSAGE = "El motivo de la cancelación es obligatorio."
ALREADY_CANCELLED_MESSAGE = "La reserva ya está cancelada."
NOT_CANCELLABLE_MESSAGE = "La reserva no se puede cancelar en su estado actual."
ALREADY_ENDED_MESSAGE = "La reserva ya terminó y no se puede cancelar."
# The requester cancels a reservation that is still waiting or confirmed, before it starts.
OWN_CANCELLABLE_STATUSES = (RequestStatus.PENDING, RequestStatus.APPROVED)
ALREADY_STARTED_MESSAGE = "Solo puedes cancelar la reserva antes de la hora de inicio."
OWN_CANCEL_REASON = "Cancelada por el usuario."


def _local_now() -> datetime.datetime:
    # Reservation dates and times are local and naive, like in validate_reservation().
    return timezone.localtime().replace(tzinfo=None)


def cancel_reservation(
    reservation: SpaceReservation,
    actor,
    reason: str,
    *,
    statuses: tuple = CANCELLABLE_STATUSES,
    reason_category: str = "",
) -> SpaceReservation:
    """Cancel one space reservation (HU-19 inbox and HU-20 blocks reuse it).

    Moves its ServiceRequest to CANCELLED with closed_at, records the change in
    ServiceRequestHistory (changed_by=actor, reason) and notifies the requester with
    REQUEST_CANCELLED (the e-mail goes out after the commit). Only this reservation
    changes: blocks and other reservations are left untouched.

    Returns the same reservation with `service_request` already updated.
    Raises rest_framework's ValidationError (400 in a view) when `reason` is empty,
    the current status is not in `statuses` or the reservation already ended (it
    happened: cancelling it would rewrite the history); nothing is saved in that case.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": [REASON_REQUIRED_MESSAGE]})
    if datetime.datetime.combine(reservation.date, reservation.end_time) <= _local_now():
        raise ValidationError({"detail": [ALREADY_ENDED_MESSAGE]})

    with transaction.atomic():
        # Lock the request so two simultaneous cancellations cannot both pass the check.
        service_request = (
            ServiceRequest.objects.select_for_update()
            .select_related("requester")
            .get(pk=reservation.service_request_id)
        )
        previous_status = service_request.status
        if previous_status == RequestStatus.CANCELLED:
            raise ValidationError({"detail": [ALREADY_CANCELLED_MESSAGE]})
        if previous_status not in statuses:
            raise ValidationError({"detail": [NOT_CANCELLABLE_MESSAGE]})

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
            {
                "space": reservation.space.name,
                "date": reservation.date.isoformat(),
                "start_time": reservation.start_time.strftime("%H:%M"),
                "end_time": reservation.end_time.strftime("%H:%M"),
                "reason": reason,
            },
            service_request,
        )

    reservation.service_request = service_request
    return reservation


def cancel_own_reservation(reservation: SpaceReservation, user, reason: str = ""):
    """The requester cancels their own pending reservation before it starts, or an
    approved one until the deadline (`cancel-min-hours`, table 2.5).

    The caller already checked that `user` is the requester (404 otherwise). The reason
    is optional; the rest (lock, history, statistics, e-mail) is cancel_reservation().
    """
    if datetime.datetime.combine(reservation.date, reservation.start_time) <= _local_now():
        raise ValidationError({"detail": [ALREADY_STARTED_MESSAGE]})
    start = timezone.make_aware(datetime.datetime.combine(reservation.date, reservation.start_time))
    # A pending request can always be withdrawn; the deadline binds approved bookings.
    approved = reservation.service_request.status == RequestStatus.APPROVED
    if approved and (message := cancel_error(start)):
        raise ValidationError({"detail": [message]})
    return cancel_reservation(
        reservation,
        user,
        (reason or "").strip() or OWN_CANCEL_REASON,
        statuses=OWN_CANCELLABLE_STATUSES,
        reason_category=ReasonCategory.CANCELLED_BY_USER,
    )


# --- Reservation management (HU-19) ----------------------------------------------------

APPROVABLE_STATUSES = (RequestStatus.PENDING, RequestStatus.RESCHEDULE_PROPOSED)
REJECTABLE_STATUSES = (RequestStatus.PENDING,)
# Same statuses that can be cancelled: the reservation is still alive.
MODIFIABLE_STATUSES = CANCELLABLE_STATUSES

ALREADY_APPROVED_MESSAGE = "La reserva ya está aprobada."
NOT_APPROVABLE_MESSAGE = "Solo se pueden aprobar reservas pendientes o con nueva fecha propuesta."
REJECT_REASON_REQUIRED_MESSAGE = "El motivo del rechazo es obligatorio."
ALREADY_REJECTED_MESSAGE = "La reserva ya está rechazada."
NOT_REJECTABLE_MESSAGE = "Solo se pueden rechazar reservas pendientes."
NOT_MODIFIABLE_MESSAGE = "No se puede modificar una reserva {status}."
NO_CHANGES_MESSAGE = "No hay cambios para guardar."

# Fields of SpaceReservation that modify_space_reservation() accepts.
MODIFIABLE_FIELDS = (
    "space",
    "date",
    "start_time",
    "end_time",
    "purpose",
    "estimated_attendees",
    "additional_requirements",
)
# Changing any of these can create a conflict (the capacity does not limit).
SCHEDULING_FIELDS = ("space", "date", "start_time", "end_time")


def _lock_request(reservation: SpaceReservation) -> ServiceRequest:
    """The reservation's request, locked and read again from the database, so the
    status checks use the current value and two simultaneous changes are serialized.
    Call it inside transaction.atomic()."""
    return (
        ServiceRequest.objects.select_for_update()
        .select_related("requester")
        .get(pk=reservation.service_request_id)
    )


def _reservation_context(reservation: SpaceReservation, **extra) -> dict:
    return {
        "space": reservation.space.name,
        "date": reservation.date.isoformat(),
        "start_time": reservation.start_time.strftime("%H:%M"),
        "end_time": reservation.end_time.strftime("%H:%M"),
        **extra,
    }


def approve_reservation(reservation: SpaceReservation, actor, reason: str = "") -> dict:
    """Approve a pending (or rescheduled) reservation (HU-19).

    Capacity and conflicts are checked again, excluding the reservation itself: a
    block or another reservation may have taken the time since it was requested.
    Returns the same shape as create_space_reservation(): {"valid": True,
    "reservation": ...} or validate_reservation()'s error dict (nothing saved).
    Raises ValidationError when the current status cannot be approved.
    """
    reason = (reason or "").strip()
    with transaction.atomic():
        service_request = _lock_request(reservation)
        if service_request.status == RequestStatus.APPROVED:
            raise ValidationError({"detail": [ALREADY_APPROVED_MESSAGE]})
        if service_request.status not in APPROVABLE_STATUSES:
            raise ValidationError({"detail": [NOT_APPROVABLE_MESSAGE]})

        validation = validate_reservation(
            space=reservation.space,
            date=reservation.date,
            start_time=reservation.start_time,
            end_time=reservation.end_time,
            exclude_id=reservation.pk,
        )
        if not validation["valid"]:
            return validation

        change_status(service_request, actor, RequestStatus.APPROVED, reason)
        notify(
            EventType.REQUEST_APPROVED,
            service_request.requester,
            _reservation_context(reservation, reason=reason),
            service_request,
        )

    reservation.service_request = service_request
    return {"valid": True, "reservation": reservation}


def reject_reservation(
    reservation: SpaceReservation, actor, reason: str, reason_category: str = ""
) -> SpaceReservation:
    """Reject a pending reservation with a mandatory reason (HU-19).

    Closes the request (closed_at), records the history and notifies the requester
    with REQUEST_REJECTED. Raises ValidationError (nothing saved) when the reason is
    empty or the current status cannot be rejected.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": [REJECT_REASON_REQUIRED_MESSAGE]})

    with transaction.atomic():
        service_request = _lock_request(reservation)
        if service_request.status == RequestStatus.REJECTED:
            raise ValidationError({"detail": [ALREADY_REJECTED_MESSAGE]})
        if service_request.status not in REJECTABLE_STATUSES:
            raise ValidationError({"detail": [NOT_REJECTABLE_MESSAGE]})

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
            _reservation_context(reservation, reason=reason),
            service_request,
        )

    reservation.service_request = service_request
    return reservation


def _describe_changes(reservation: SpaceReservation, changes: dict) -> str:
    """Human-readable summary of the changes for the history (in Spanish)."""
    parts = []
    if "space" in changes:
        parts.append(f"espacio {reservation.space.name} → {changes['space'].name}")
    if "date" in changes:
        parts.append(f"fecha {reservation.date.isoformat()} → {changes['date'].isoformat()}")
    if "start_time" in changes or "end_time" in changes:
        start = changes.get("start_time", reservation.start_time)
        end = changes.get("end_time", reservation.end_time)
        parts.append(
            f"horario {reservation.start_time:%H:%M}-{reservation.end_time:%H:%M} → "
            f"{start:%H:%M}-{end:%H:%M}"
        )
    if "estimated_attendees" in changes:
        parts.append(
            f"asistentes {reservation.estimated_attendees} → {changes['estimated_attendees']}"
        )
    if "purpose" in changes:
        parts.append("propósito actualizado")
    if "additional_requirements" in changes:
        parts.append("requerimientos adicionales actualizados")
    return "Reserva modificada: " + "; ".join(parts) + "."


def modify_space_reservation(
    reservation: SpaceReservation, actor, changes: dict, reason: str = ""
) -> dict:
    """Change the date, hours, space, purpose or attendees of a reservation (HU-19).

    `changes` holds only the fields to change (keys of MODIFIABLE_FIELDS). When the
    space, date or hours change, availability and conflicts are checked with
    validate_reservation(exclude_id=reservation.pk), so the reservation never
    conflicts with itself. The status is kept; the history records the change
    (previous = new = current status) and the requester gets REQUEST_MODIFIED.

    Returns {"valid": True, "reservation": ...} or validate_reservation()'s error
    dict (nothing saved). Raises ValidationError when the status cannot be modified
    or nothing changes.
    """
    unknown = set(changes) - set(MODIFIABLE_FIELDS)
    if unknown:
        raise ValueError(f"Fields that cannot be modified: {sorted(unknown)}")
    reason = (reason or "").strip()

    with transaction.atomic():
        # Spaces before the request, in the same order as create_space_block(), which
        # locks the space and then the requests it cancels.
        locked = _lock_spaces(reservation.space, changes.get("space", reservation.space))
        if "space" in changes:
            changes["space"] = locked[changes["space"].pk]
        service_request = _lock_request(reservation)
        if service_request.status not in MODIFIABLE_STATUSES:
            raise ValidationError(
                {
                    "detail": [
                        NOT_MODIFIABLE_MESSAGE.format(
                            status=service_request.get_status_display().lower()
                        )
                    ]
                }
            )
        reservation = SpaceReservation.objects.select_related("space").get(pk=reservation.pk)
        changes = {
            field: value for field, value in changes.items() if getattr(reservation, field) != value
        }
        if not changes:
            raise ValidationError({"detail": [NO_CHANGES_MESSAGE]})

        if any(field in changes for field in SCHEDULING_FIELDS):
            validation = validate_reservation(
                space=changes.get("space", reservation.space),
                date=changes.get("date", reservation.date),
                start_time=changes.get("start_time", reservation.start_time),
                end_time=changes.get("end_time", reservation.end_time),
                exclude_id=reservation.pk,
            )
            if not validation["valid"]:
                return validation

        description = _describe_changes(reservation, changes)
        for field, value in changes.items():
            setattr(reservation, field, value)
        reservation.save(update_fields=[*changes, "updated_at"])
        note_change(
            service_request, actor, f"{description} Motivo: {reason}" if reason else description
        )
        notify(
            EventType.REQUEST_MODIFIED,
            service_request.requester,
            _reservation_context(reservation, changes=description, reason=reason),
            service_request,
        )

    reservation.service_request = service_request
    return {"valid": True, "reservation": reservation}


# --- Blocks (HU-20) --------------------------------------------------------------------

BLOCK_CANCELLATION_REASON = "Bloqueo institucional: {reason}"
BLOCK_ALREADY_CANCELLED_MESSAGE = "El bloqueo ya estaba cancelado."
BLOCK_ALREADY_ENDED_MESSAGE = "El bloqueo ya terminó: no se puede cancelar."


def create_space_block(
    space: Space,
    start_date: datetime.date,
    end_date: datetime.date,
    start_time: datetime.time | None,
    end_time: datetime.time | None,
    reason: str,
    actor,
) -> tuple[SpaceBlock, list[SpaceReservation]]:
    """Block `space` and cancel the reservations it takes away (HU-20).

    Without hours the block covers whole days. Everything happens in one transaction:
    the block is created (created_by = updated_by = actor) and each affected
    reservation is cancelled through cancel_reservation(), which records its history
    and notifies the requester. The affected reservations are looked up again here, so
    a reservation made after the preview is cancelled too; one that someone else
    closed in the meantime is skipped.

    Returns (block, cancelled reservations). The caller asks for confirmation first:
    this function does not.
    """
    reason = reason.strip()
    with transaction.atomic():
        # A reservation being requested at the same time either commits first (and is
        # cancelled below) or waits and then sees the block.
        space = _lock_spaces(space)[space.pk]
        block = SpaceBlock.objects.create(
            space=space,
            start_date=start_date,
            end_date=end_date,
            start_time=start_time,
            end_time=end_time,
            reason=reason,
            created_by=actor,
            updated_by=actor,
        )
        cancelled = []
        cancellation_reason = BLOCK_CANCELLATION_REASON.format(reason=reason)
        for reservation in affected_reservations(space, start_date, end_date, start_time, end_time):
            try:
                cancelled.append(
                    cancel_reservation(
                        reservation,
                        actor,
                        cancellation_reason,
                        reason_category=ReasonCategory.INSTITUTIONAL_BLOCK,
                    )
                )
            except ValidationError:
                # Closed by someone else after the lookup: nothing left to cancel.
                # cancel_reservation() runs in its own savepoint, so the block stays.
                continue
    return block, cancelled


def cancel_space_block(block: SpaceBlock, reason: str, actor) -> SpaceBlock:
    """Lift a block: it stays saved as cancelled, with the reason and who did it (HU-20).

    Its time slots are free again for new reservations. The reservations the block
    cancelled when it was created are not restored.
    """
    reason = reason.strip()
    if not reason:
        raise ValidationError({"reason": [REASON_REQUIRED_MESSAGE]})
    with transaction.atomic():
        block = SpaceBlock.objects.select_for_update().get(pk=block.pk)
        if block.cancelled_at is not None:
            raise ValidationError({"detail": [BLOCK_ALREADY_CANCELLED_MESSAGE]})
        if block.end_date < timezone.localdate():
            raise ValidationError({"detail": [BLOCK_ALREADY_ENDED_MESSAGE]})
        block.cancelled_at = timezone.now()
        block.cancel_reason = reason
        block.updated_by = actor
        block.save(update_fields=["cancelled_at", "cancel_reason", "updated_by", "updated_at"])
    return block


# --- Automatic closing of past reservations --------------------------------------------

# Approved (or in progress) and already over: the reservation happened.
HAPPENED_STATUSES = (RequestStatus.APPROVED, RequestStatus.IN_PROGRESS)
# Still waiting for a decision when it starts: it can no longer be approved.
UNDECIDED_STATUSES = (RequestStatus.PENDING, RequestStatus.RESCHEDULE_PROPOSED)
COMPLETED_REASON = "Finalizada automáticamente: la reserva ya terminó."
EXPIRED_REASON = "Cancelada automáticamente: no se aprobó antes de la hora de inicio."


def close_past_reservations() -> tuple[int, int, int]:
    """Close the reservations whose time already passed.

    An approved reservation that ended becomes COMPLETED (no e-mail: nothing changes
    for the user). A pending one whose start passed can no longer be approved
    (validate_reservation rejects past times), so it becomes CANCELLED and the user is
    told. Each one runs in its own transaction: a failure is logged and the others go on.
    Running it again changes nothing. Returns (completed, expired, failed).
    """
    now = _local_now()
    ended = Q(date__lt=now.date()) | Q(date=now.date(), end_time__lte=now.time())
    started = Q(date__lt=now.date()) | Q(date=now.date(), start_time__lte=now.time())
    candidates = (
        SpaceReservation.objects.filter(
            Q(ended, service_request__status__in=HAPPENED_STATUSES)
            | Q(started, service_request__status__in=UNDECIDED_STATUSES)
        )
        .select_related("space")
        .order_by("pk")
    )
    closed, failed = close_each(
        candidates, lambda reservation: _close_past_reservation(reservation, now)
    )
    return closed[RequestStatus.COMPLETED], closed[RequestStatus.CANCELLED], failed


@transaction.atomic
def _close_past_reservation(reservation: SpaceReservation, now: datetime.datetime) -> str | None:
    """Close one reservation with its status read again under lock; the new status or None."""
    service_request = _lock_request(reservation)
    start = datetime.datetime.combine(reservation.date, reservation.start_time)
    end = datetime.datetime.combine(reservation.date, reservation.end_time)
    if service_request.status in HAPPENED_STATUSES and end <= now:
        change_status(service_request, None, RequestStatus.COMPLETED, COMPLETED_REASON, close=True)
        return RequestStatus.COMPLETED
    if service_request.status in UNDECIDED_STATUSES and start <= now:
        change_status(
            service_request,
            None,
            RequestStatus.CANCELLED,
            EXPIRED_REASON,
            close=True,
            reason_category=ReasonCategory.EXPIRED_UNAPPROVED,
        )
        notify(
            EventType.REQUEST_CANCELLED,
            service_request.requester,
            _reservation_context(reservation, reason=EXPIRED_REASON),
            service_request,
        )
        return RequestStatus.CANCELLED
    return None  # changed by someone else since the lookup
