"""Reserved tablet loans nobody picked up are cancelled once their block ends."""

import datetime

import pytest
from django.utils import timezone

from apps.core.models import RequestStatus, ServiceRequest
from apps.notifications.models import EventType, Notification
from apps.statistics.models import StatisticalRecord
from apps.tablets import services
from apps.tablets.services import NOT_PICKED_UP_REASON, close_unclaimed_loans

from .conftest import EIGHT, LOAN_DAY, TEN, make_loan, make_tablet

pytestmark = pytest.mark.django_db

YESTERDAY = timezone.localdate() - datetime.timedelta(days=1)


@pytest.fixture
def tablet():
    return make_tablet("TAB-01")


def status_of(loan):
    return ServiceRequest.objects.get(pk=loan.service_request_id).status


def test_a_loan_not_picked_up_is_cancelled_and_the_user_told(
    student, tablet, django_capture_on_commit_callbacks
):
    loan = make_loan(tablet, student, day=YESTERDAY)

    with django_capture_on_commit_callbacks(execute=True):
        assert close_unclaimed_loans() == (1, 0)

    service_request = ServiceRequest.objects.get(pk=loan.service_request_id)
    assert service_request.status == RequestStatus.CANCELLED
    assert service_request.closed_at is not None
    last = service_request.history.last()
    assert (last.changed_by, last.reason) == (None, NOT_PICKED_UP_REASON)
    assert Notification.objects.filter(
        service_request=service_request, event_type=EventType.REQUEST_CANCELLED
    ).exists()
    assert StatisticalRecord.objects.get(service_request=service_request).final_status == (
        RequestStatus.CANCELLED
    )


def test_it_waits_one_hour_after_the_start(student, tablet, monkeypatch):
    today = timezone.localdate()
    loan = make_loan(tablet, student, day=today, start=EIGHT, end=TEN)

    def at(hour, minute=0):
        moment = timezone.make_aware(datetime.datetime.combine(today, datetime.time(hour, minute)))
        monkeypatch.setattr(timezone, "now", lambda: moment)
        monkeypatch.setattr(timezone, "localtime", lambda value=None: moment)

    at(8, 59)  # tablet-pickup-minutes (60): the user may still come
    assert close_unclaimed_loans() == (0, 0)
    at(9)
    assert close_unclaimed_loans() == (1, 0)
    assert status_of(loan) == RequestStatus.CANCELLED


@pytest.mark.parametrize(
    "status",
    [
        RequestStatus.IN_PROGRESS,
        RequestStatus.OVERDUE,
        RequestStatus.COMPLETED,
        RequestStatus.CANCELLED,
    ],
)
def test_delivered_or_closed_loans_are_left_alone(student, tablet, status):
    loan = make_loan(tablet, student, day=YESTERDAY, status=status)

    assert close_unclaimed_loans() == (0, 0)
    assert status_of(loan) == status


def test_a_future_loan_is_left_alone(student, tablet):
    loan = make_loan(tablet, student, day=LOAN_DAY)

    assert close_unclaimed_loans() == (0, 0)
    assert status_of(loan) == RequestStatus.APPROVED


def test_running_it_twice_changes_nothing_more(student, tablet):
    loan = make_loan(tablet, student, day=YESTERDAY)

    close_unclaimed_loans()
    assert close_unclaimed_loans() == (0, 0)
    assert ServiceRequest.objects.get(pk=loan.service_request_id).history.count() == 1


def test_one_failure_does_not_stop_the_others(student, tablet, monkeypatch):
    first = make_loan(tablet, student, day=YESTERDAY)
    second = make_loan(make_tablet("TAB-02"), student, day=YESTERDAY)
    real = services._close_unclaimed_loan

    def flaky(loan):
        if loan.pk == first.pk:
            raise RuntimeError("boom")
        return real(loan)

    monkeypatch.setattr(services, "_close_unclaimed_loan", flaky)

    assert close_unclaimed_loans() == (1, 1)
    assert status_of(first) == RequestStatus.APPROVED
    assert status_of(second) == RequestStatus.CANCELLED
