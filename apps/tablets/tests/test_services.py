"""Shared tablet functions: availability and loan assignment (Iteration 3, block 1)."""

import datetime

import pytest

from apps.core.models import RequestStatus
from apps.tablets.models import OperationalStatus
from apps.tablets.selectors import available_tablets
from apps.tablets.services import NoTabletAvailable, request_loan
from apps.tablets.tests.conftest import (
    EIGHT,
    NEXT_MONDAY,
    NOON,
    TEN,
    make_loan,
    make_tablet,
    make_user,
)

pytestmark = pytest.mark.django_db


def at(time, day=NEXT_MONDAY):
    return datetime.datetime.combine(day, time)


class TestAvailableTablets:
    def test_only_operational_tablets_without_overlapping_loans(self, student):
        free = make_tablet("T-01")
        lent = make_tablet("T-02")
        make_tablet("T-03", operational_status=OperationalStatus.DAMAGED)
        make_loan(lent, student, start=EIGHT, end=TEN)

        assert list(available_tablets(at(EIGHT), at(TEN))) == [free]
        # Back to back with the loan: both are free.
        assert set(available_tablets(at(TEN), at(NOON))) == {free, lent}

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
    def test_which_loan_statuses_keep_the_tablet_busy(self, student, status, busy):
        tablet = make_tablet("T-01")
        make_loan(tablet, student, status=status)
        assert (tablet not in available_tablets(at(EIGHT), at(TEN))) is busy


class TestRequestLoan:
    def test_assigns_a_free_tablet_until_the_end_of_the_block(self, student):
        make_tablet("T-01")
        loan = request_loan(student, NEXT_MONDAY, EIGHT)

        assert loan.tablet.internal_code == "T-01"
        assert (loan.due_date, loan.due_time) == (NEXT_MONDAY, TEN)
        assert loan.service_request.status == RequestStatus.APPROVED

    def test_without_tablets_answers_409_with_the_next_free_blocks(self, student):
        tablet = make_tablet("T-01")
        make_loan(tablet, student, start=EIGHT, end=TEN)

        with pytest.raises(NoTabletAvailable) as error:
            request_loan(make_user("otra@unicesar.edu.co", "8100"), NEXT_MONDAY, EIGHT)

        next_slots = error.value.detail["next_slots"]
        assert next_slots[0] == {
            "date": NEXT_MONDAY.isoformat(),
            "start": "10:00",
            "end": "12:00",
            "available": 1,
        }
