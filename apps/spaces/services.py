"""Conflict detection, creation and cancellation of space reservations (RF-18 / RF-19)."""

import datetime

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.models import RequestStatus, RequestType, ServiceRequest, ServiceRequestHistory
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.spaces.availability import ACTIVE_REQUEST_STATUSES, get_availability
from apps.spaces.models import Space, SpaceBlock, SpaceReservation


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
    estimated_attendees: int,
    exclude_id: int | None = None,
) -> dict:
    """
    Valida la capacidad y la disponibilidad de un espacio para una fecha y hora dadas.
    Si hay conflicto de capacidad o de horario, retorna los detalles y hasta 3 alternativas.
    """
    # 1. Validar capacidad de asistentes
    if estimated_attendees > space.capacity:
        return {
            "valid": False,
            "error_code": "CAPACITY_EXCEEDED",
            "message": (
                f"El número de asistentes ({estimated_attendees}) "
                f"excede la capacidad máxima del espacio ({space.capacity})."
            ),
        }

    # 2. Construir datetimes combinados para la validación de conflictos
    start_dt = datetime.datetime.combine(date, start_time)
    end_dt = datetime.datetime.combine(date, end_time)

    # 3. Validar solapamientos usando find_conflicts
    conflict_data = find_conflicts(space, start_dt, end_dt, exclude_id=exclude_id)

    if conflict_data["conflict"]:
        # Si hay conflicto, obtenemos la disponibilidad del día para sugerir alternativas
        day_availability = get_availability(space, date, date)

        alternative_slots = []
        if day_availability and day_availability[0].slots:
            requested_duration = end_dt - start_dt

            for slot in day_availability[0].slots:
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

    return {
        "valid": True,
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
) -> dict:
    """Crea una nueva reserva de espacio y valida capacidad y disponibilidad."""
    validation = validate_reservation(
        space=space,
        date=date,
        start_time=start_time,
        end_time=end_time,
        estimated_attendees=estimated_attendees,
        exclude_id=exclude_id,
    )
    if not validation["valid"]:
        return validation

    service_request = ServiceRequest.objects.create(
        requester=user,
        request_type=RequestType.SPACE_RESERVATION,
        status=RequestStatus.PENDING,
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
    )
    ServiceRequestHistory.objects.create(
        request=service_request,
        previous_status="",
        new_status=RequestStatus.PENDING,
        changed_by=user,
        reason="Solicitud creada por el usuario.",
    )
    notify(
        EventType.REQUEST_CREATED,
        user,
        {
            "space": space.id,
            "date": date.isoformat(),
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "attendees": estimated_attendees,
        },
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


def cancel_reservation(reservation: SpaceReservation, actor, reason: str) -> SpaceReservation:
    """Cancel one space reservation (HU-19 inbox and HU-20 blocks reuse it).

    Moves its ServiceRequest to CANCELLED with closed_at, records the change in
    ServiceRequestHistory (changed_by=actor, reason) and notifies the requester with
    REQUEST_CANCELLED (the e-mail goes out after the commit). Only this reservation
    changes: blocks and other reservations are left untouched.

    Returns the same reservation with `service_request` already updated.
    Raises rest_framework's ValidationError (400 in a view) when `reason` is empty
    or the current status cannot be cancelled; nothing is saved in that case.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": [REASON_REQUIRED_MESSAGE]})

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
        if previous_status not in CANCELLABLE_STATUSES:
            raise ValidationError({"detail": [NOT_CANCELLABLE_MESSAGE]})

        service_request.status = RequestStatus.CANCELLED
        service_request.closed_at = timezone.now()
        service_request.save(update_fields=["status", "closed_at", "updated_at"])
        ServiceRequestHistory.objects.create(
            request=service_request,
            previous_status=previous_status,
            new_status=RequestStatus.CANCELLED,
            changed_by=actor,
            reason=reason,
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
