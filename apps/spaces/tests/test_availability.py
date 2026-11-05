"""get_availability(): franjas disponibles, reservadas y bloqueadas por día (HU-17)."""

import datetime

import pytest
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType, ServiceRequest, User, UserType
from apps.spaces.availability import (
    AVAILABLE,
    BLOCKED,
    CLOSED_LIBRARY,
    CLOSED_NO_HOURS,
    CLOSED_SPACE,
    MAX_DAYS,
    RESERVED,
    Slot,
    active_reservations,
    future_reservations,
    get_availability,
)
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceSchedule, SpaceStatus
from apps.system_config.models import AttentionSchedule, Holiday

pytestmark = pytest.mark.django_db

MONDAY = datetime.date(2026, 10, 19)
TUESDAY = datetime.date(2026, 10, 20)
SATURDAY = datetime.date(2026, 10, 24)


def t(hour, minute=0):
    return datetime.time(hour, minute)


@pytest.fixture
def user():
    return User.objects.create_user(
        email="ana@unicesar.edu.co",
        institutional_id="1001",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


@pytest.fixture
def sala():
    space = Space.objects.create(name="Sala de Juntas", capacity=12)
    for weekday in range(5):  # Monday to Friday, 08:00-12:00 and 14:00-18:00
        SpaceSchedule.objects.create(
            space=space, day_of_week=weekday, start_time=t(8), end_time=t(12)
        )
        SpaceSchedule.objects.create(
            space=space, day_of_week=weekday, start_time=t(14), end_time=t(18)
        )
    return space


def reserve(space, user, day, start, end, status=RequestStatus.PENDING):
    request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=request,
        space=space,
        date=day,
        start_time=start,
        end_time=end,
        purpose="Reunión",
        estimated_attendees=4,
    )


def only_day(space, day):
    (result,) = get_availability(space, day, day)
    return result


def test_free_day_has_the_opening_hours_as_available(sala):
    day = only_day(sala, MONDAY)

    assert day.is_open
    assert day.slots == (Slot(t(8), t(12), AVAILABLE), Slot(t(14), t(18), AVAILABLE))


def test_reservation_in_progress_holds_its_time(sala, user):
    reserve(sala, user, MONDAY, t(8), t(9), status=RequestStatus.IN_PROGRESS)

    assert only_day(sala, MONDAY).slots[0] == Slot(t(8), t(9), RESERVED)


def test_reservations_split_the_hours(sala, user):
    reserve(sala, user, MONDAY, t(9), t(10))
    reserve(sala, user, MONDAY, t(10), t(11), status=RequestStatus.APPROVED)

    day = only_day(sala, MONDAY)

    assert day.slots[:3] == (
        Slot(t(8), t(9), AVAILABLE),
        Slot(t(9), t(11), RESERVED),  # two touching reservations read as one
        Slot(t(11), t(12), AVAILABLE),
    )


@pytest.mark.parametrize(
    "status", [RequestStatus.REJECTED, RequestStatus.CANCELLED, RequestStatus.COMPLETED]
)
def test_closed_reservations_free_their_time(sala, user, status):
    reserve(sala, user, MONDAY, t(9), t(10), status=status)

    assert only_day(sala, MONDAY).slots[0] == Slot(t(8), t(12), AVAILABLE)
    assert not active_reservations(sala, MONDAY, MONDAY).exists()


def test_partial_block_wins_over_a_reservation(sala, user):
    reserve(sala, user, MONDAY, t(9), t(11))
    SpaceBlock.objects.create(
        space=sala,
        start_date=MONDAY,
        end_date=MONDAY,
        start_time=t(10),
        end_time=t(12),
        reason="Evento institucional",
    )

    assert only_day(sala, MONDAY).slots[:3] == (
        Slot(t(8), t(9), AVAILABLE),
        Slot(t(9), t(10), RESERVED),
        Slot(t(10), t(12), BLOCKED),
    )


def test_full_day_block_over_a_range_of_dates(sala):
    SpaceBlock.objects.create(
        space=sala, start_date=MONDAY, end_date=TUESDAY, reason="Mantenimiento"
    )

    days = get_availability(sala, MONDAY, TUESDAY + datetime.timedelta(days=1))

    assert days[0].slots == (Slot(t(8), t(12), BLOCKED), Slot(t(14), t(18), BLOCKED))
    assert days[1].slots == days[0].slots
    assert days[2].slots[0].state == AVAILABLE


def test_cancelled_block_frees_its_time(sala):
    SpaceBlock.objects.create(
        space=sala, start_date=MONDAY, end_date=MONDAY, reason="x", cancelled_at=timezone.now()
    )

    assert only_day(sala, MONDAY).slots[0] == Slot(t(8), t(12), AVAILABLE)


def test_holiday_is_closed(sala):
    Holiday.objects.create(date=MONDAY, name="Día de la Raza")

    day = only_day(sala, MONDAY)

    assert not day.is_open
    assert day.closed_reason == "Festivo: Día de la Raza."
    assert day.slots == ()


def test_day_the_library_does_not_attend_is_closed(sala):
    SpaceSchedule.objects.create(space=sala, day_of_week=5, start_time=t(8), end_time=t(12))

    # Without an attention schedule the library attends Monday to Friday.
    assert only_day(sala, SATURDAY).closed_reason == CLOSED_LIBRARY


def test_day_without_space_hours_is_closed(sala):
    AttentionSchedule.objects.create(day_of_week=5, opening_time=t(7), closing_time=t(13))
    AttentionSchedule.objects.create(day_of_week=0, opening_time=t(7), closing_time=t(19))

    assert only_day(sala, SATURDAY).closed_reason == CLOSED_NO_HOURS


def test_space_hours_are_cut_to_the_library_hours(sala):
    AttentionSchedule.objects.create(day_of_week=0, opening_time=t(9), closing_time=t(17))

    assert only_day(sala, MONDAY).slots == (
        Slot(t(9), t(12), AVAILABLE),
        Slot(t(14), t(17), AVAILABLE),
    )


def test_inactive_hours_are_ignored(sala):
    SpaceSchedule.objects.filter(space=sala, day_of_week=0, start_time=t(14)).update(
        is_active=False
    )

    assert only_day(sala, MONDAY).slots == (Slot(t(8), t(12), AVAILABLE),)


@pytest.mark.parametrize("status", [SpaceStatus.MAINTENANCE, SpaceStatus.INACTIVE])
def test_unavailable_space_is_closed_every_day(sala, status):
    sala.status = status
    sala.save()

    days = get_availability(sala, MONDAY, TUESDAY)

    assert [d.closed_reason for d in days] == [CLOSED_SPACE, CLOSED_SPACE]


def test_other_spaces_do_not_interfere(sala, user):
    otra = Space.objects.create(name="Hemeroteca", capacity=30)
    reserve(otra, user, MONDAY, t(8), t(12))
    SpaceBlock.objects.create(space=otra, start_date=MONDAY, end_date=MONDAY, reason="x")

    assert only_day(sala, MONDAY).slots[0] == Slot(t(8), t(12), AVAILABLE)


def test_one_entry_per_date_in_order(sala):
    days = get_availability(sala, MONDAY, MONDAY + datetime.timedelta(days=6))

    assert [d.date for d in days] == [MONDAY + datetime.timedelta(days=i) for i in range(7)]


def test_invalid_ranges(sala):
    with pytest.raises(ValueError):
        get_availability(sala, TUESDAY, MONDAY)
    with pytest.raises(ValueError):
        get_availability(sala, MONDAY, MONDAY + datetime.timedelta(days=MAX_DAYS))


def test_future_reservations_today_only_counts_what_has_not_ended(sala, user):
    ended = reserve(sala, user, MONDAY, t(8), t(9))
    running = reserve(sala, user, MONDAY, t(9), t(11))
    tomorrow = reserve(sala, user, TUESDAY, t(8), t(9), status=RequestStatus.APPROVED)
    reserve(sala, user, TUESDAY, t(9), t(10), status=RequestStatus.CANCELLED)
    now = timezone.make_aware(datetime.datetime.combine(MONDAY, t(10)))

    assert list(future_reservations(sala, now=now)) == [running, tomorrow]
    assert ended not in future_reservations(sala, now=now)
