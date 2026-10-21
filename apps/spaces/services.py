"""Conflict detection for space reservations (RF-18 / HU-18)."""

import datetime

from django.db import transaction
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType, ServiceRequest, ServiceRequestHistory
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.spaces.availability import ACTIVE_REQUEST_STATUSES, get_availability
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceStatus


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
    if space.status != SpaceStatus.ACTIVE:
        return {
            "valid": False,
            "error_code": "SPACE_INACTIVE",
            "message": "El espacio no está disponible.",
        }
    if date < timezone.localtime().date():
        return {
            "valid": False,
            "error_code": "PAST_DATE",
            "message": "No se pueden reservar fechas pasadas.",
        }
    day_availability = get_availability(space, date, date)[0]
    if not day_availability.is_open:
        return {
            "valid": False,
            "error_code": "OUT_OF_SCHEDULE",
            "message": "El espacio no está disponible en esa fecha.",
        }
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
    # 2. Detectar conflictos con reservas existentes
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

    # 3. Verificar que la franja solicitada cae dentro de un slot disponible
    fits = any(
        slot.state == "available" and slot.start <= start_time and end_time <= slot.end
        for slot in day_availability.slots
    )
    if not fits:
        return {
            "valid": False,
            "error_code": "OUT_OF_SCHEDULE",
            "message": "La reserva está fuera del horario de atención.",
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
