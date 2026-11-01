"""HU-14, CA2 · Two people booking the last place at the same time."""

import threading

from django.db import connection

from apps.advisories.services import SlotTaken, book_slot, generate_slots
from apps.advisories.tests.conftest import make_schedule, make_user


def test_two_simultaneous_bookings_of_the_last_place(committed_db, topic, facilitator):
    """HU-14, CA2: only one of two people asking at once for the last place gets it."""
    schedule = make_schedule(topic, facilitator)
    generate_slots(schedule)
    slot = schedule.slots.first()
    users = [make_user(f"u{i}@unicesar.edu.co", f"95{i}") for i in range(2)]
    barrier = threading.Barrier(2)
    results = []

    def book(user):
        try:
            barrier.wait()
            book_slot(slot, user, "Asesoría")
            results.append("booked")
        except SlotTaken:
            results.append("taken")
        finally:
            connection.close()

    threads = [threading.Thread(target=book, args=(user,)) for user in users]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == ["booked", "taken"]
    assert slot.appointments.count() == 1
