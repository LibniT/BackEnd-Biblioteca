"""Automatic closing of past space reservations (command close_past_requests)."""

import datetime

import pytest
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType, ServiceRequest, User, UserType
from apps.notifications.models import EventType, Notification
from apps.spaces import services
from apps.spaces.models import Space, SpaceReservation
from apps.spaces.services import COMPLETED_REASON, EXPIRED_REASON, close_past_reservations
from apps.statistics.models import StatisticalRecord

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
YESTERDAY = TODAY - datetime.timedelta(days=1)
TOMORROW = TODAY + datetime.timedelta(days=1)


@pytest.fixture
def owner():
    return User.objects.create_user(
        email="ana@unicesar.edu.co",
        institutional_id="1001",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


@pytest.fixture
def space():
    return Space.objects.create(name="Sala de Juntas", capacity=12)


def make_reservation(space, owner, status, day, start=datetime.time(9), end=datetime.time(11)):
    service_request = ServiceRequest.objects.create(
        requester=owner, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=day,
        start_time=start,
        end_time=end,
        purpose="Reunión",
        estimated_attendees=5,
    )


def status_of(reservation):
    return ServiceRequest.objects.get(pk=reservation.service_request_id).status


def test_an_approved_reservation_that_ended_is_completed_silently(
    space, owner, django_capture_on_commit_callbacks
):
    reservation = make_reservation(space, owner, RequestStatus.APPROVED, YESTERDAY)

    with django_capture_on_commit_callbacks(execute=True):
        assert close_past_reservations() == (1, 0, 0)

    service_request = ServiceRequest.objects.get(pk=reservation.service_request_id)
    assert service_request.status == RequestStatus.COMPLETED
    assert service_request.closed_at is not None
    last = service_request.history.last()
    assert (last.previous_status, last.changed_by, last.reason) == (
        RequestStatus.APPROVED,
        None,
        COMPLETED_REASON,
    )
    assert not Notification.objects.filter(service_request=service_request).exists()
    assert StatisticalRecord.objects.get(service_request=service_request).final_status == (
        RequestStatus.COMPLETED
    )


def test_a_pending_reservation_that_started_is_cancelled_and_the_user_told(
    space, owner, django_capture_on_commit_callbacks
):
    reservation = make_reservation(space, owner, RequestStatus.PENDING, YESTERDAY)

    with django_capture_on_commit_callbacks(execute=True):
        assert close_past_reservations() == (0, 1, 0)

    service_request = ServiceRequest.objects.get(pk=reservation.service_request_id)
    assert service_request.status == RequestStatus.CANCELLED
    assert service_request.history.last().reason == EXPIRED_REASON
    assert Notification.objects.filter(
        service_request=service_request, event_type=EventType.REQUEST_CANCELLED
    ).exists()


def test_the_limits_use_the_local_time(space, owner, monkeypatch):
    """Approved: closed at its end time. Pending: closed at its start time."""
    approved = make_reservation(space, owner, RequestStatus.APPROVED, TODAY)
    pending = make_reservation(
        space, owner, RequestStatus.PENDING, TODAY, start=datetime.time(13), end=datetime.time(15)
    )

    def at(hour, minute=0):
        moment = datetime.datetime.combine(TODAY, datetime.time(hour, minute))
        monkeypatch.setattr(services, "_local_now", lambda: moment)

    at(10, 59)  # during the approved one, before the pending one
    assert close_past_reservations() == (0, 0, 0)
    at(11)  # the approved one just ended
    assert close_past_reservations() == (1, 0, 0)
    at(12, 59)
    assert close_past_reservations() == (0, 0, 0)
    at(13)  # the pending one just started
    assert close_past_reservations() == (0, 1, 0)
    assert (status_of(approved), status_of(pending)) == (
        RequestStatus.COMPLETED,
        RequestStatus.CANCELLED,
    )


@pytest.mark.parametrize(
    ("status", "day"),
    [
        (RequestStatus.APPROVED, TOMORROW),
        (RequestStatus.PENDING, TOMORROW),
        (RequestStatus.CANCELLED, YESTERDAY),
        (RequestStatus.REJECTED, YESTERDAY),
        (RequestStatus.COMPLETED, YESTERDAY),
    ],
)
def test_future_or_closed_reservations_are_left_alone(space, owner, status, day):
    reservation = make_reservation(space, owner, status, day)

    assert close_past_reservations() == (0, 0, 0)
    assert status_of(reservation) == status


def test_running_it_twice_changes_nothing_more(space, owner):
    reservation = make_reservation(space, owner, RequestStatus.APPROVED, YESTERDAY)

    close_past_reservations()
    assert close_past_reservations() == (0, 0, 0)
    assert ServiceRequest.objects.get(pk=reservation.service_request_id).history.count() == 1


def test_one_failure_does_not_stop_the_others(space, owner, monkeypatch):
    first = make_reservation(space, owner, RequestStatus.APPROVED, YESTERDAY)
    second = make_reservation(
        space,
        owner,
        RequestStatus.APPROVED,
        YESTERDAY,
        start=datetime.time(14),
        end=datetime.time(15),
    )
    real = services._close_past_reservation

    def flaky(reservation, now):
        if reservation.pk == first.pk:
            raise RuntimeError("boom")
        return real(reservation, now)

    monkeypatch.setattr(services, "_close_past_reservation", flaky)

    assert close_past_reservations() == (1, 0, 1)
    assert (status_of(first), status_of(second)) == (
        RequestStatus.APPROVED,
        RequestStatus.COMPLETED,
    )
