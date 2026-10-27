"""Shared advisory functions: overlap, slot generation and booking (Iteration 3, block 1)."""

import datetime

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.advisories.models import (
    AdvisorySchedule,
    AdvisoryScheduleException,
    ExceptionType,
    SlotStatus,
)
from apps.advisories.services import (
    ALREADY_BOOKED_MESSAGE,
    SlotTaken,
    book_slot,
    cancel_appointment,
    generate_slots,
    validate_session_overlap,
)
from apps.advisories.tests.conftest import (
    NEXT_MONDAY,
    make_appointment,
    make_schedule,
    make_user,
)
from apps.core.models import DayOfWeek, RequestStatus
from apps.system_config.models import Holiday

pytestmark = pytest.mark.django_db

EIGHT, NINE, TEN = datetime.time(8), datetime.time(9), datetime.time(10)


class TestValidateSessionOverlap:
    def unsaved(self, schedule, **changes):
        values = {
            field: getattr(schedule, field)
            for field in (
                "topic_id",
                "facilitator_id",
                "start_date",
                "end_date",
                "start_time",
                "end_time",
                "slot_duration",
                "capacity",
                "modality",
            )
        }
        return AdvisorySchedule(**{**values, **changes})

    def test_same_facilitator_day_hours_and_validity_is_rejected(self, topic, facilitator):
        existing = make_schedule(topic, facilitator)
        candidate = self.unsaved(existing, start_time=NINE, end_time=datetime.time(11))

        with pytest.raises(ValidationError) as error:
            validate_session_overlap(candidate, [DayOfWeek.MONDAY])
        assert "se cruza con otra del mismo facilitador" in str(error.value.detail)

    @pytest.mark.parametrize(
        "changes, days",
        [
            ({}, [DayOfWeek.TUESDAY]),  # another weekday
            ({"start_time": TEN, "end_time": datetime.time(12)}, [DayOfWeek.MONDAY]),  # touching
            (
                {
                    "start_date": NEXT_MONDAY + datetime.timedelta(days=14),
                    "end_date": NEXT_MONDAY + datetime.timedelta(days=30),
                },
                [DayOfWeek.MONDAY],
            ),  # later validity
        ],
    )
    def test_no_overlap_passes(self, topic, facilitator, changes, days):
        existing = make_schedule(topic, facilitator)
        validate_session_overlap(self.unsaved(existing, **changes), days)

    def test_other_facilitator_and_itself_are_ignored(self, topic, facilitator):
        existing = make_schedule(topic, facilitator)
        other = make_user("otro@unicesar.edu.co", "9100")

        validate_session_overlap(self.unsaved(existing, facilitator_id=other.pk), [0])
        validate_session_overlap(existing, [DayOfWeek.MONDAY])

    def test_inactive_schedules_do_not_count(self, topic, facilitator):
        existing = make_schedule(topic, facilitator, is_active=False)
        validate_session_overlap(self.unsaved(existing, is_active=True), [DayOfWeek.MONDAY])


class TestGenerateSlots:
    def test_slots_by_weekday_hours_and_duration(self, topic, facilitator):
        schedule = make_schedule(topic, facilitator, days=(DayOfWeek.MONDAY, DayOfWeek.WEDNESDAY))

        generate_slots(schedule)

        slots = list(schedule.slots.values_list("date", "start_time", "end_time"))
        monday, wednesday = NEXT_MONDAY, NEXT_MONDAY + datetime.timedelta(days=2)
        week = datetime.timedelta(days=7)
        expected_days = [monday, wednesday, monday + week, wednesday + week]
        assert slots == [
            (day, start, end)
            for day in expected_days
            for start, end in ((EIGHT, NINE), (NINE, TEN))
        ]

    def test_a_last_piece_shorter_than_the_duration_is_not_offered(self, topic, facilitator):
        schedule = make_schedule(topic, facilitator, end_time=datetime.time(9, 30))
        generate_slots(schedule)
        assert set(schedule.slots.values_list("start_time", flat=True)) == {EIGHT}

    def test_exceptions_and_holidays_are_skipped(self, topic, facilitator):
        schedule = make_schedule(topic, facilitator)
        second_monday = NEXT_MONDAY + datetime.timedelta(days=7)
        AdvisoryScheduleException.objects.create(
            schedule=schedule,
            date=NEXT_MONDAY,
            exception_type=ExceptionType.PARTIAL,
            start_time=EIGHT,
            end_time=NINE,
        )
        Holiday.objects.create(date=second_monday, name="Festivo")

        generate_slots(schedule)

        assert list(schedule.slots.values_list("date", "start_time")) == [(NEXT_MONDAY, NINE)]

    def test_regenerating_deactivates_free_slots_and_keeps_booked_ones(
        self, topic, facilitator, student
    ):
        schedule = make_schedule(topic, facilitator)
        generate_slots(schedule)
        booked = schedule.slots.get(date=NEXT_MONDAY, start_time=EIGHT)
        make_appointment(booked, student)

        AdvisoryScheduleException.objects.create(schedule=schedule, date=NEXT_MONDAY)
        conflicts = generate_slots(schedule)

        assert conflicts == [booked]
        booked.refresh_from_db()
        # Its appointment is kept, but the slot takes no new bookings.
        assert booked.status == SlotStatus.CANCELLED
        assert booked.appointments.get().service_request.status == RequestStatus.APPROVED
        free = schedule.slots.get(date=NEXT_MONDAY, start_time=NINE)
        assert free.status == SlotStatus.CANCELLED

    def test_a_capacity_change_reaches_booked_slots(self, topic, facilitator, student):
        schedule = make_schedule(topic, facilitator)
        generate_slots(schedule)
        booked = schedule.slots.get(date=NEXT_MONDAY, start_time=EIGHT)
        book_slot(booked, student, "x")
        booked.refresh_from_db()
        assert booked.status == SlotStatus.FULL

        schedule.capacity = 3
        schedule.save()
        generate_slots(schedule)

        booked.refresh_from_db()
        assert (booked.capacity, booked.status) == (3, SlotStatus.AVAILABLE)

    def test_regenerating_twice_creates_nothing_new(self, topic, facilitator):
        schedule = make_schedule(topic, facilitator)
        generate_slots(schedule)
        generate_slots(schedule)
        assert schedule.slots.count() == 4


class TestBookSlot:
    @pytest.fixture
    def slot(self, topic, facilitator):
        schedule = make_schedule(topic, facilitator, capacity=2)
        generate_slots(schedule)
        return schedule.slots.first()

    def test_books_until_full(self, slot, student):
        other = make_user("otra@unicesar.edu.co", "9101")

        first = book_slot(slot, student, "Normas APA para mi tesis")
        assert first.service_request.status == RequestStatus.APPROVED
        book_slot(slot, other, "Citas")

        slot.refresh_from_db()
        assert slot.status == SlotStatus.FULL
        with pytest.raises(SlotTaken):
            book_slot(slot, make_user("tercera@unicesar.edu.co", "9102"), "x")

    def test_the_same_user_cannot_book_twice(self, slot, student):
        book_slot(slot, student, "x")
        with pytest.raises(ValidationError) as error:
            book_slot(slot, student, "x")
        assert ALREADY_BOOKED_MESSAGE in str(error.value.detail)

    def test_cancelled_or_past_slots_are_refused(self, slot, student):
        slot.status = SlotStatus.CANCELLED
        slot.save()
        with pytest.raises(ValidationError):
            book_slot(slot, student, "x")

        slot.status = SlotStatus.AVAILABLE
        slot.date = timezone.localdate() - datetime.timedelta(days=1)
        slot.save()
        with pytest.raises(ValidationError):
            book_slot(slot, student, "x")


def test_an_excluded_slot_with_a_booking_takes_no_more_bookings(topic, facilitator, student):
    """HU-13, CA3: neither its free places nor a cancelled place are offered again."""
    schedule = make_schedule(topic, facilitator, capacity=2)
    generate_slots(schedule)
    slot = schedule.slots.get(date=NEXT_MONDAY, start_time=EIGHT)
    appointment = book_slot(slot, student, "x")
    AdvisoryScheduleException.objects.create(schedule=schedule, date=NEXT_MONDAY)
    generate_slots(schedule)

    with pytest.raises(ValidationError):
        book_slot(slot, make_user("otra@unicesar.edu.co", "9103"), "x")

    cancel_appointment(appointment, student)
    slot.refresh_from_db()
    assert slot.status == SlotStatus.CANCELLED
