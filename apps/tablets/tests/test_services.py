"""Shared tablet functions: availability and loan assignment (Iteration 3, block 1)."""

import datetime
import threading

import pytest
from django.db import connection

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


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_requests_for_the_last_tablet():
    """HU-22: only one of two people asking at once for the last tablet gets it."""
    make_tablet("T-01")
    users = [make_user(f"u{i}@unicesar.edu.co", f"85{i}") for i in range(2)]
    barrier = threading.Barrier(2)
    results = []

    def request(user):
        try:
            barrier.wait()
            request_loan(user, NEXT_MONDAY, EIGHT)
            results.append("lent")
        except NoTabletAvailable:
            results.append("none")
        finally:
            connection.close()

    threads = [threading.Thread(target=request, args=(user,)) for user in users]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == ["lent", "none"]
