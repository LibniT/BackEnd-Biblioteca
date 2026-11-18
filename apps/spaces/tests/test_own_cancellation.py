"""The requester cancels their own space reservation; nobody cancels one that already ended."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import (
    RequestStatus,
    RequestType,
    Role,
    ServiceRequest,
    User,
    UserRole,
    UserType,
)
from apps.notifications.models import EventType, Notification
from apps.spaces.models import Space, SpaceReservation
from apps.spaces.services import ALREADY_ENDED_MESSAGE, ALREADY_STARTED_MESSAGE
from apps.statistics.models import StatisticalRecord

pytestmark = pytest.mark.django_db

# Beyond the 24 h cancellation deadline (cancel-min-hours).
TOMORROW = timezone.localdate() + datetime.timedelta(days=3)


def make_user(email, role=None):
    user = User.objects.create_user(
        email=email,
        institutional_id=email.split("@")[0],
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )
    if role:
        UserRole.objects.create(user=user, role=Role.objects.get(code=role))
    return user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def owner():
    return make_user("ana@unicesar.edu.co")


@pytest.fixture
def space():
    return Space.objects.create(name="Sala de Juntas", capacity=12)


def make_reservation(space, requester, status=RequestStatus.APPROVED, day=TOMORROW, start=9):
    service_request = ServiceRequest.objects.create(
        requester=requester, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=day,
        start_time=datetime.time(start, 0),
        end_time=datetime.time(start + 2, 0),
        purpose="Reunión",
        estimated_attendees=5,
    )


def cancel_url(reservation):
    return reverse("spaces:reservation-cancel", args=[reservation.service_request_id])


class TestOwnCancellation:
    @pytest.mark.parametrize("status", [RequestStatus.PENDING, RequestStatus.APPROVED])
    def test_owner_cancels_before_it_starts(
        self, owner, space, status, django_capture_on_commit_callbacks
    ):
        reservation = make_reservation(space, owner, status)

        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(owner).post(cancel_url(reservation), {"reason": "Ya no"})

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.CANCELLED
        service_request = ServiceRequest.objects.get(pk=reservation.service_request_id)
        assert service_request.closed_at is not None
        last = service_request.history.last()
        assert (last.previous_status, last.new_status) == (status, RequestStatus.CANCELLED)
        assert (last.changed_by, last.reason) == (owner, "Ya no")
        assert Notification.objects.filter(
            service_request=service_request, event_type=EventType.REQUEST_CANCELLED
        ).exists()
        record = StatisticalRecord.objects.get(service_request=service_request)
        assert record.final_status == RequestStatus.CANCELLED

    def test_the_reason_is_optional(self, owner, space):
        reservation = make_reservation(space, owner)

        client_for(owner).post(cancel_url(reservation))

        history = ServiceRequest.objects.get(pk=reservation.service_request_id).history.last()
        assert history.reason == "Cancelada por el usuario."

    def test_someone_elses_reservation_is_404(self, owner, space):
        reservation = make_reservation(space, owner)
        other = make_user("otro@unicesar.edu.co")

        response = client_for(other).post(cancel_url(reservation))

        assert response.status_code == 404
        assert reservation.service_request.status == RequestStatus.APPROVED

    def test_anonymous_is_401(self, owner, space):
        reservation = make_reservation(space, owner)
        assert APIClient().post(cancel_url(reservation)).status_code == 401

    @pytest.mark.parametrize(
        "status",
        [RequestStatus.CANCELLED, RequestStatus.REJECTED, RequestStatus.IN_PROGRESS],
    )
    def test_other_statuses_are_400(self, owner, space, status):
        reservation = make_reservation(space, owner, status)

        response = client_for(owner).post(cancel_url(reservation))

        assert response.status_code == 400
        assert ServiceRequest.objects.get(pk=reservation.service_request_id).status == status

    def test_a_started_reservation_cannot_be_cancelled_by_its_owner(self, owner, space):
        reservation = make_reservation(space, owner, day=timezone.localdate(), start=0)
        # The whole day: it started at 00:00 and has not ended.
        reservation.end_time = datetime.time(23, 59, 59)
        reservation.save(update_fields=["end_time"])

        response = client_for(owner).post(cancel_url(reservation))

        assert response.status_code == 400
        assert ALREADY_STARTED_MESSAGE in str(response.json())

    def test_less_than_24_hours_before_is_400(self, owner, space):
        start = timezone.localtime() + datetime.timedelta(hours=20)
        reservation = make_reservation(space, owner, day=start.date(), start=0)
        reservation.start_time = start.time().replace(microsecond=0)
        reservation.end_time = datetime.time(23, 59, 59)
        reservation.save(update_fields=["start_time", "end_time"])
        if reservation.start_time >= reservation.end_time:
            pytest.skip("Right before midnight the range does not fit in one day.")

        response = client_for(owner).post(cancel_url(reservation))

        assert response.status_code == 400
        assert "24 horas" in str(response.json())
        assert ServiceRequest.objects.get(pk=reservation.service_request_id).status == (
            RequestStatus.APPROVED
        )

    def test_a_pending_request_can_be_withdrawn_the_day_before(self, owner, space):
        reservation = make_reservation(space, owner, status=RequestStatus.PENDING, start=7)

        assert client_for(owner).post(cancel_url(reservation)).status_code == 200

    def test_cancelling_twice_is_400(self, owner, space):
        reservation = make_reservation(space, owner)
        client = client_for(owner)

        assert client.post(cancel_url(reservation)).status_code == 200
        assert client.post(cancel_url(reservation)).status_code == 400
        assert ServiceRequest.objects.get(pk=reservation.service_request_id).history.count() == 1


class TestStaffCannotCancelWhatAlreadyHappened:
    def test_ended_reservation_is_400_for_staff(self, owner, space):
        staff = make_user("staff@unicesar.edu.co", role="gestor_espacios")
        yesterday = timezone.localdate() - datetime.timedelta(days=1)
        reservation = make_reservation(space, owner, day=yesterday)

        response = client_for(staff).post(
            reverse("spaces:manage-reservation-cancel", args=[reservation.pk]),
            {"reason": "Corrección"},
        )

        assert response.status_code == 400
        assert ALREADY_ENDED_MESSAGE in str(response.json())
        assert ServiceRequest.objects.get(pk=reservation.service_request_id).status == (
            RequestStatus.APPROVED
        )
