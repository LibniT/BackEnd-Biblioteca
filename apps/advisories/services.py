"""Advisory schedules, slots and appointments (RF-13, RF-14, RF-15).

The status of an appointment lives in its ServiceRequest (RF-08):
APPROVED = booked, CANCELLED = cancelled, COMPLETED = recorded by the facilitator
(attended True = attended, False = no show).
"""

import datetime

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

from apps.core.models import RequestStatus, RequestType, ServiceRequest
from apps.core.services import change_status, close_each, note_change, open_request
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.system_config.business_days import int_parameter
from apps.system_config.models import Holiday

from .models import (
    AdvisoryAppointment,
    AdvisorySchedule,
    AdvisoryScheduleException,
    AdvisorySlot,
    ExceptionType,
    SlotStatus,
)

BOOKED = RequestStatus.APPROVED

OVERLAP_MESSAGE = (
    "La jornada se cruza con otra del mismo facilitador ({other}). Ajusta los días, el "
    "horario o la vigencia."
)
SLOT_NOT_AVAILABLE_MESSAGE = "La franja no está disponible."
SLOT_TAKEN_MESSAGE = "La franja se ocupó mientras reservabas. Elige otra."
ALREADY_BOOKED_MESSAGE = "Ya tienes una cita en esta franja."
NOT_ACTIVE_MESSAGE = "La cita no está activa."
CANCEL_TOO_LATE_MESSAGE = "Solo puedes cancelar o reprogramar hasta {hours} horas antes de la cita."
# General parameter (HU-28); settings.ADVISORY_CANCEL_HOURS is the default if it is missing.
CANCEL_HOURS_PARAMETER = "cancel-min-hours"
SAME_SLOT_MESSAGE = "Elige una franja distinta a la de tu cita."
RECORD_TOO_EARLY_MESSAGE = "Solo puedes registrar el resultado después de la hora de inicio."
RECORD_CANCELLED_MESSAGE = "No se puede registrar el resultado de una cita cancelada."


class SlotTaken(APIException):
    """The last place of the slot was taken by someone else (HU-14, CA2)."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = SLOT_TAKEN_MESSAGE
    default_code = "slot_taken"


def slot_start(slot: AdvisorySlot) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(slot.date, slot.start_time))


# --- Schedules and slots (HU-13) ---------------------------------------------------------


def validate_session_overlap(schedule: AdvisorySchedule, days) -> None:
    """Raise ValidationError if an active schedule of the same facilitator shares a
    weekday, overlaps in hours and in validity (HU-13, CA2). `schedule` may be unsaved."""
    if not schedule.is_active:
        return
    other = (
        AdvisorySchedule.objects.filter(
            facilitator_id=schedule.facilitator_id,
            is_active=True,
            start_date__lte=schedule.end_date,
            end_date__gte=schedule.start_date,
            start_time__lt=schedule.end_time,
            end_time__gt=schedule.start_time,
            days__day_of_week__in=list(days),
        )
        .exclude(pk=schedule.pk)
        .select_related("topic")
        .distinct()
        .first()
    )
    if other is not None:
        description = f"{other.topic}, {other.start_time:%H:%M}-{other.end_time:%H:%M}"
        raise ValidationError({"detail": [OVERLAP_MESSAGE.format(other=description)]})


def _excluded(exception: AdvisoryScheduleException, start, end) -> bool:
    if exception.exception_type == ExceptionType.FULL_DAY:
        return True
    return exception.start_time < end and exception.end_time > start


def _desired_slots(schedule: AdvisorySchedule) -> dict:
    """{(date, start_time): end_time} of every slot the schedule should offer."""
    if not schedule.is_active:
        return {}
    weekdays = set(schedule.days.values_list("day_of_week", flat=True))
    exceptions: dict[datetime.date, list] = {}
    for exception in schedule.exceptions.all():
        exceptions.setdefault(exception.date, []).append(exception)
    # The library is closed on holidays, so no slot is offered either.
    holidays = set(
        Holiday.objects.filter(date__range=(schedule.start_date, schedule.end_date)).values_list(
            "date", flat=True
        )
    )
    step = datetime.timedelta(minutes=schedule.slot_duration)
    desired = {}
    day = schedule.start_date
    while day <= schedule.end_date:
        if day.weekday() in weekdays and day not in holidays:
            start = datetime.datetime.combine(day, schedule.start_time)
            close = datetime.datetime.combine(day, schedule.end_time)
            while start + step <= close:
                end = start + step
                if not any(
                    _excluded(exc, start.time(), end.time()) for exc in exceptions.get(day, [])
                ):
                    desired[(day, start.time())] = end.time()
                start = end
        day += datetime.timedelta(days=1)
    return desired


@transaction.atomic
def generate_slots(schedule: AdvisorySchedule) -> list[AdvisorySlot]:
    """Create, update or deactivate the slots of `schedule` (HU-13, CA1 and CA3).

    Slots inside the validity, on its weekdays and hours, skipping exceptions and
    holidays. A slot that is no longer offered is deactivated (CANCELLED), never
    deleted; if it has booked appointments they are kept and the slot is returned so
    the caller can show them for review. A booked slot still offered keeps its hours
    and only follows a capacity change (never below its bookings).
    """
    desired = _desired_slots(schedule)
    # Locked in pk order, like reschedule_appointment(), so they cannot deadlock.
    slots = {
        (slot.date, slot.start_time): slot
        for slot in schedule.slots.select_for_update().order_by("pk")
    }
    booked = dict(
        AdvisoryAppointment.objects.filter(slot__schedule=schedule, service_request__status=BOOKED)
        .values("slot")
        .annotate(count=Count("id"))
        .values_list("slot", "count")
    )
    now = timezone.now()
    to_update, conflicts = [], []
    for key, slot in slots.items():
        taken = booked.get(slot.pk, 0)
        if taken and key not in desired:
            # Its appointments are kept for review, but it takes no new bookings.
            conflicts.append(slot)
            slot.status = SlotStatus.CANCELLED
        elif taken:
            # Keep its hours and bookings; follow a capacity change, never below the bookings.
            slot.capacity = max(schedule.capacity, taken)
            slot.status = SlotStatus.FULL if taken >= slot.capacity else SlotStatus.AVAILABLE
        elif key in desired:
            slot.status = SlotStatus.AVAILABLE
            slot.end_time = desired[key]
            slot.capacity = schedule.capacity
        else:
            slot.status = SlotStatus.CANCELLED
        slot.updated_at = now  # bulk_update skips auto_now
        to_update.append(slot)
    AdvisorySlot.objects.bulk_update(to_update, ["status", "end_time", "capacity", "updated_at"])
    AdvisorySlot.objects.bulk_create(
        AdvisorySlot(
            schedule=schedule,
            date=day,
            start_time=start,
            end_time=end,
            capacity=schedule.capacity,
        )
        for (day, start), end in desired.items()
        if (day, start) not in slots
    )
    return conflicts


# --- Appointments (HU-14) ----------------------------------------------------------------


def _appointment_context(appointment: AdvisoryAppointment) -> dict:
    slot = appointment.slot
    return {
        "topic": slot.schedule.topic.name,
        "facilitator": slot.schedule.facilitator.get_full_name(),
        "date": slot.date.strftime("%d/%m/%Y"),
        "start_time": slot.start_time.strftime("%H:%M"),
        "end_time": slot.end_time.strftime("%H:%M"),
        "cancel_hours": cancel_hours(),
    }


def cancel_hours() -> int:
    """Hours before an appointment until which it can be cancelled or rescheduled."""
    return max(int_parameter(CANCEL_HOURS_PARAMETER, settings.ADVISORY_CANCEL_HOURS), 0)


@transaction.atomic
def book_slot(slot: AdvisorySlot, user, need: str, *, rescheduled_from=None):
    """Book one place of `slot` for `user` (HU-14, CA1).

    The slot row is locked, so two people asking for its last place are served one
    after the other: the second gets SlotTaken (409, CA2). Raises ValidationError
    when the slot is not offered or the user already has a place in it.
    """
    slot = (
        AdvisorySlot.objects.select_for_update(of=("self",))
        .select_related("schedule__topic", "schedule__facilitator")
        .get(pk=slot.pk)
    )
    schedule = slot.schedule
    if (
        slot.status == SlotStatus.CANCELLED
        or not schedule.is_active
        or not schedule.topic.is_active
        or slot_start(slot) <= timezone.now()
    ):
        raise ValidationError({"slot": [SLOT_NOT_AVAILABLE_MESSAGE]})
    active = slot.appointments.filter(service_request__status=BOOKED)
    if active.filter(service_request__requester=user).exists():
        raise ValidationError({"slot": [ALREADY_BOOKED_MESSAGE]})
    taken = active.count()
    if taken >= slot.capacity:
        raise SlotTaken()

    service_request = open_request(
        requester=user,
        request_type=RequestType.ADVISORY,
        status=BOOKED,
        actor=user,
        reason=(
            f"Cita reprogramada desde la #{rescheduled_from.service_request_id}."
            if rescheduled_from
            else "Cita agendada por el usuario."
        ),
    )
    appointment = AdvisoryAppointment.objects.create(
        service_request=service_request,
        slot=slot,
        need_description=need,
        rescheduled_from=rescheduled_from,
    )
    if taken + 1 >= slot.capacity:
        slot.status = SlotStatus.FULL
        slot.save(update_fields=["status", "updated_at"])
    return appointment


def book_appointment(slot: AdvisorySlot, user, need: str) -> AdvisoryAppointment:
    """book_slot() + the confirmation e-mail (HU-14, CA1)."""
    with transaction.atomic():
        appointment = book_slot(slot, user, need)
        notify(
            EventType.REQUEST_CREATED,
            user,
            _appointment_context(appointment),
            appointment.service_request,
        )
    return appointment


@transaction.atomic
def cancel_appointment(appointment: AdvisoryAppointment, actor, *, notify_user=True, reason=""):
    """Cancel a booked appointment and free its place (HU-14, CA3).

    Allowed until cancel_hours() before the start; later → ValidationError.
    """
    service_request = ServiceRequest.objects.select_for_update().get(
        pk=appointment.service_request_id
    )
    if service_request.status != BOOKED:
        raise ValidationError({"detail": [NOT_ACTIVE_MESSAGE]})
    slot = AdvisorySlot.objects.select_for_update().get(pk=appointment.slot_id)
    hours = cancel_hours()
    if slot_start(slot) - timezone.now() < datetime.timedelta(hours=hours):
        raise ValidationError({"detail": [CANCEL_TOO_LATE_MESSAGE.format(hours=hours)]})

    change_status(
        service_request,
        actor,
        RequestStatus.CANCELLED,
        reason or "Cancelada por el usuario.",
        close=True,
    )
    appointment.cancelled_at = timezone.now()
    appointment.save(update_fields=["cancelled_at", "updated_at"])
    if slot.status == SlotStatus.FULL:
        slot.status = SlotStatus.AVAILABLE
        slot.save(update_fields=["status", "updated_at"])
    if notify_user:
        notify(
            EventType.REQUEST_CANCELLED,
            service_request.requester,
            _appointment_context(appointment),
            service_request,
        )
    return appointment


@transaction.atomic
def reschedule_appointment(appointment: AdvisoryAppointment, new_slot: AdvisorySlot, user):
    """Cancel `appointment` and book `new_slot` in one transaction: if the new slot is
    not available, the old appointment stays as it was (HU-14)."""
    if new_slot.pk == appointment.slot_id:
        raise ValidationError({"slot": [SAME_SLOT_MESSAGE]})
    # Lock both slots in pk order first: two people swapping slots would otherwise
    # each hold one lock and wait for the other (deadlock).
    list(
        AdvisorySlot.objects.select_for_update()
        .filter(pk__in=[appointment.slot_id, new_slot.pk])
        .order_by("pk")
    )
    cancel_appointment(appointment, user, notify_user=False, reason="Reprogramada por el usuario.")
    new = book_slot(new_slot, user, appointment.need_description, rescheduled_from=appointment)
    notify(EventType.REQUEST_MODIFIED, user, _appointment_context(new), new.service_request)
    return new


# --- Facilitator agenda (HU-15) ----------------------------------------------------------


@transaction.atomic
def record_appointment(appointment: AdvisoryAppointment, actor, *, attended: bool, result=""):
    """Record attendance and notes, only once the appointment has started (HU-15, CA3).

    It can be corrected later; a cancelled appointment cannot be recorded.
    """
    service_request = ServiceRequest.objects.select_for_update().get(
        pk=appointment.service_request_id
    )
    if service_request.status not in (BOOKED, RequestStatus.COMPLETED):
        raise ValidationError({"detail": [RECORD_CANCELLED_MESSAGE]})
    if timezone.now() < slot_start(appointment.slot):
        raise ValidationError({"detail": [RECORD_TOO_EARLY_MESSAGE]})

    reason = "Asistió." if attended else "No asistió."
    if service_request.status == BOOKED:
        change_status(service_request, actor, RequestStatus.COMPLETED, reason, close=True)
    else:
        note_change(service_request, actor, f"Registro corregido: {reason}")
    appointment.attended = attended
    appointment.result = result
    appointment.save(update_fields=["attended", "result", "updated_at"])
    return appointment


# --- Automatic closing of appointments nobody recorded ---------------------------------

UNRECORDED_REASON = (
    "Finalizada automáticamente: la cita terminó y el facilitador no registró el resultado."
)


def close_unrecorded_appointments() -> tuple[int, int]:
    """Close the booked appointments whose slot ended without a record.

    They become COMPLETED with `attended` still empty (unknown), not CANCELLED, so the
    facilitator can still record what really happened: record_appointment() accepts a
    completed appointment as a correction. No e-mail: nothing changes for the user.
    Running it again changes nothing. Returns (completed, failed).
    """
    now = timezone.localtime()
    ended = Q(slot__date__lt=now.date()) | Q(slot__date=now.date(), slot__end_time__lte=now.time())
    appointments = (
        AdvisoryAppointment.objects.filter(ended, service_request__status=BOOKED)
        .select_related("slot")
        .order_by("pk")
    )
    closed, failed = close_each(appointments, _close_unrecorded_appointment)
    return closed[RequestStatus.COMPLETED], failed


@transaction.atomic
def _close_unrecorded_appointment(appointment: AdvisoryAppointment) -> str | None:
    service_request = ServiceRequest.objects.select_for_update().get(
        pk=appointment.service_request_id
    )
    if service_request.status != BOOKED:
        return None  # recorded or cancelled while the job was running
    slot = appointment.slot
    if timezone.make_aware(datetime.datetime.combine(slot.date, slot.end_time)) > timezone.now():
        return None
    change_status(service_request, None, RequestStatus.COMPLETED, UNRECORDED_REASON, close=True)
    return RequestStatus.COMPLETED
