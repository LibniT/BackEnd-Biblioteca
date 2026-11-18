"""Shared tablet functions: availability and loan assignment (Iteration 3, block 1)."""

import datetime

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.models import RequestStatus
from apps.system_config.models import AttentionSchedule
from apps.tablets.models import OperationalStatus
from apps.tablets.selectors import free_count
from apps.tablets.services import ALREADY_HAS_LOAN_MESSAGE, NoTabletAvailable, request_loan
from apps.tablets.tests.conftest import (
    EIGHT,
    LOAN_DAY,
    NOON,
    TEN,
    make_loan,
    make_tablet,
    make_user,
)

pytestmark = pytest.mark.django_db


def at(time, day=LOAN_DAY):
    return datetime.datetime.combine(day, time)


class TestFreeCount:
    def test_operational_tablets_minus_overlapping_loans(self, student):
        make_tablet("T-01")
        lent = make_tablet("T-02")
        make_tablet("T-03", operational_status=OperationalStatus.DAMAGED)
        make_loan(lent, student, start=EIGHT, end=TEN)
        # A reserved loan holds a place even before it has a tablet.
        make_loan(None, make_user("otra@unicesar.edu.co", "8100"), start=EIGHT, end=TEN)

        assert free_count(at(EIGHT), at(TEN)) == 0
        # Back to back with the loans: both tablets are free.
        assert free_count(at(TEN), at(NOON)) == 2

    @pytest.mark.parametrize(
        "status, busy",
        [
            (RequestStatus.APPROVED, True),
            (RequestStatus.IN_PROGRESS, True),
            (RequestStatus.OVERDUE, True),
            (RequestStatus.COMPLETED, False),
            (RequestStatus.CANCELLED, False),
        ],
    )
    def test_which_loan_statuses_hold_a_place(self, student, status, busy):
        tablet = make_tablet("T-01")
        make_loan(tablet, student, status=status)
        assert free_count(at(EIGHT), at(TEN)) == (0 if busy else 1)

    def test_loans_one_after_the_other_share_a_tablet(self, student):
        make_tablet("T-01")
        make_tablet("T-02")
        make_loan(None, student, start=EIGHT, end=TEN)
        make_loan(None, make_user("otra@unicesar.edu.co", "8100"), start=TEN, end=NOON)
        # Both overlap 9:00-11:00, but never at the same moment: one tablet stays free.
        assert free_count(at(datetime.time(9)), at(datetime.time(11))) == 1

    def test_a_tablet_handed_over_early_is_busy_from_now(self, student):
        tablet = make_tablet("T-01")
        make_loan(
            tablet, student, start=NOON, end=datetime.time(15), status=RequestStatus.IN_PROGRESS
        )
        assert free_count(at(EIGHT), at(TEN)) == 0

    def test_a_tablet_still_out_after_its_due_time_stays_busy(self, student):
        tablet = make_tablet("T-01")
        long_ago = LOAN_DAY - datetime.timedelta(days=30)
        make_loan(tablet, student, day=long_ago, status=RequestStatus.IN_PROGRESS)
        assert free_count(at(EIGHT), at(TEN)) == 0


class TestRequestLoan:
    def test_reserves_three_hours_without_assigning_a_tablet(self, student):
        make_tablet("T-01")
        loan = request_loan(student, LOAN_DAY, EIGHT)

        assert loan.tablet is None  # assigned when it is handed over (decision 8)
        assert (loan.due_date, loan.due_time) == (LOAN_DAY, datetime.time(11))
        assert loan.service_request.status == RequestStatus.APPROVED

    def test_up_to_four_hours(self, student):
        make_tablet("T-01")

        assert request_loan(student, LOAN_DAY, EIGHT, 4).due_time == NOON
        with pytest.raises(ValidationError) as error:
            request_loan(make_user("otra@unicesar.edu.co", "8100"), LOAN_DAY, EIGHT, 5)
        assert "máximo 4 horas" in str(error.value.detail)

    def test_inside_the_opening_hours(self, student):
        make_tablet("T-01")
        AttentionSchedule.objects.create(
            day_of_week=LOAN_DAY.weekday(),
            opening_time=datetime.time(7),
            closing_time=datetime.time(21),
        )

        with pytest.raises(ValidationError) as error:
            request_loan(student, LOAN_DAY, datetime.time(19))
        assert "horario de la Biblioteca" in str(error.value.detail)
        assert request_loan(student, LOAN_DAY, datetime.time(18)).due_time == datetime.time(21)

    def test_at_most_seven_days_ahead(self, student):
        make_tablet("T-01")
        far = timezone.localdate() + datetime.timedelta(days=8)

        with pytest.raises(ValidationError) as error:
            request_loan(student, far, EIGHT)
        assert "7 días" in str(error.value.detail)

    def test_one_user_cannot_take_two_tablets_at_the_same_time(self, student):
        make_tablet("T-01")
        make_tablet("T-02")
        request_loan(student, LOAN_DAY, EIGHT)
        with pytest.raises(ValidationError) as error:
            request_loan(student, LOAN_DAY, TEN)
        assert ALREADY_HAS_LOAN_MESSAGE in str(error.value.detail)

    def test_without_tablets_answers_409_with_the_next_free_hours(self, student):
        tablet = make_tablet("T-01")
        make_loan(tablet, student, start=EIGHT, end=TEN)

        with pytest.raises(NoTabletAvailable) as error:
            request_loan(make_user("otra@unicesar.edu.co", "8100"), LOAN_DAY, EIGHT)

        next_slots = error.value.detail["next_slots"]
        assert next_slots[0] == {
            "date": LOAN_DAY.isoformat(),
            "start": "10:00",
            "end": "13:00",
            "available": 1,
        }
