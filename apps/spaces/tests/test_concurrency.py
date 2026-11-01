"""Simultaneous operations on the same space (HU-18, HU-19 and HU-20).

Each thread uses its own database connection, so these tests need committed_db.
"""

import datetime
import threading

from django.db import connection
from django.utils import timezone

from apps.core.models import User, UserType
from apps.spaces.availability import active_reservations
from apps.spaces.models import Space, SpaceSchedule
from apps.spaces.services import create_space_block, create_space_reservation

TEN = datetime.time(10)
ELEVEN = datetime.time(11)


def make_user(email, institutional_id):
    return User.objects.create_user(
        email=email,
        institutional_id=institutional_id,
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


def make_space():
    space = Space.objects.create(name="Sala de Juntas", capacity=10)
    for weekday in range(7):
        SpaceSchedule.objects.create(
            space=space,
            day_of_week=weekday,
            start_time=datetime.time(8),
            end_time=datetime.time(18),
        )
    return space


def next_weekday():
    """A Monday to Friday at least a week ahead: the library attends it."""
    day = timezone.localdate() + datetime.timedelta(days=7)
    while day.weekday() >= 5:
        day += datetime.timedelta(days=1)
    return day


def run_together(*targets):
    """Start every target at the same moment, each in its own thread and connection."""
    barrier = threading.Barrier(len(targets))
    errors = []

    def run(target):
        try:
            barrier.wait()
            target()
        except Exception as exc:  # noqa: BLE001 - re-raised in the main thread below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(target,)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if errors:
        raise errors[0]


def test_two_simultaneous_requests_for_the_same_time(committed_db):
    """HU-18: only one of two people asking at once for the same time gets it."""
    space = make_space()
    day = next_weekday()
    users = [make_user(f"u{i}@unicesar.edu.co", f"86{i}") for i in range(2)]
    results = []

    def reserve(user):
        def target():
            result = create_space_reservation(
                user=user,
                space=space,
                date=day,
                start_time=TEN,
                end_time=ELEVEN,
                estimated_attendees=4,
                purpose="Reunión",
            )
            results.append("reserved" if result["valid"] else result["error_code"])

        return target

    run_together(*(reserve(user) for user in users))

    assert sorted(results) == ["SCHEDULE_CONFLICT", "reserved"]
    assert active_reservations(space, day, day).count() == 1


def test_block_and_reservation_at_the_same_time(committed_db):
    """HU-20: a reservation requested while the block is created never survives it."""
    space = make_space()
    day = next_weekday()
    user = make_user("ana@unicesar.edu.co", "870")
    staff = make_user("staff@unicesar.edu.co", "871")

    def reserve():
        create_space_reservation(
            user=user,
            space=space,
            date=day,
            start_time=TEN,
            end_time=ELEVEN,
            estimated_attendees=4,
            purpose="Reunión",
        )

    def block():
        create_space_block(space, day, day, None, None, "Mantenimiento", staff)

    run_together(reserve, block)

    assert not active_reservations(space, day, day).exists()
