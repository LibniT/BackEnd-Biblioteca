"""HU-19 / HU-20 · Servicio de cancelación de reservas de espacios."""

import datetime

import pytest
from rest_framework.exceptions import ValidationError

from apps.core.models import (
    RequestStatus,
    RequestType,
    ServiceRequest,
    ServiceRequestHistory,
    User,
    UserType,
)
from apps.notifications.models import EventType, Notification
from apps.spaces.models import Space, SpaceBlock, SpaceReservation
from apps.spaces.services import (
    ALREADY_CANCELLED_MESSAGE,
    NOT_CANCELLABLE_MESSAGE,
    REASON_REQUIRED_MESSAGE,
    cancel_reservation,
)

pytestmark = pytest.mark.django_db

TOMORROW = datetime.date.today() + datetime.timedelta(days=1)


@pytest.fixture
def requester():
    return User.objects.create_user(
        email="ana@unicesar.edu.co",
        institutional_id="1001",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


@pytest.fixture
def staff():
    return User.objects.create_user(
        email="staff@unicesar.edu.co",
        institutional_id="9002",
        first_name="Personal",
        last_name="Espacios",
        user_type=UserType.ADMINISTRATIVE,
    )


@pytest.fixture
def space():
    return Space.objects.create(name="Sala de Juntas", capacity=12)


def make_reservation(space, requester, status, start=datetime.time(9, 0)):
    service_request = ServiceRequest.objects.create(
        requester=requester, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=TOMORROW,
        start_time=start,
        end_time=datetime.time(start.hour + 2, 0),
        purpose="Reunión",
        estimated_attendees=5,
    )


class TestCancelReservation:
    @pytest.mark.parametrize(
        "status",
        [
            RequestStatus.PENDING,
            RequestStatus.APPROVED,
            RequestStatus.IN_PROGRESS,
            RequestStatus.RESCHEDULE_PROPOSED,
        ],
    )
    def test_cancels_and_records_history(self, space, requester, staff, status):
        reservation = make_reservation(space, requester, status)

        result = cancel_reservation(reservation, staff, "  El espacio se requiere para un evento. ")

        assert result.pk == reservation.pk
        assert result.service_request.status == RequestStatus.CANCELLED
        service_request = ServiceRequest.objects.get(pk=reservation.service_request_id)
        assert service_request.status == RequestStatus.CANCELLED
        assert service_request.closed_at is not None
        history = ServiceRequestHistory.objects.get(request=service_request)
        assert history.previous_status == status
        assert history.new_status == RequestStatus.CANCELLED
        assert history.changed_by == staff
        assert history.reason == "El espacio se requiere para un evento."

    def test_notifies_the_requester(self, space, requester, staff):
        reservation = make_reservation(space, requester, RequestStatus.APPROVED)

        cancel_reservation(reservation, staff, "Mantenimiento del espacio.")

        notification = Notification.objects.get(
            service_request=reservation.service_request_id,
            event_type=EventType.REQUEST_CANCELLED,
        )
        assert notification.user == requester
        assert notification.recipient_email == "ana@unicesar.edu.co"
        assert f"#{reservation.service_request_id}" in notification.subject

    def test_requester_can_cancel_their_own_reservation(self, space, requester):
        reservation = make_reservation(space, requester, RequestStatus.PENDING)

        cancel_reservation(reservation, requester, "Ya no lo necesito.")

        history = ServiceRequestHistory.objects.get(request=reservation.service_request_id)
        assert history.changed_by == requester

    def test_only_touches_the_given_reservation(self, space, requester, staff):
        reservation = make_reservation(space, requester, RequestStatus.APPROVED)
        other = make_reservation(space, requester, RequestStatus.APPROVED, datetime.time(14, 0))
        block = SpaceBlock.objects.create(
            space=space, start_date=TOMORROW, end_date=TOMORROW, reason="Evento"
        )

        cancel_reservation(reservation, staff, "Motivo")

        other.service_request.refresh_from_db()
        assert other.service_request.status == RequestStatus.APPROVED
        assert SpaceBlock.objects.filter(pk=block.pk).exists()

    @pytest.mark.parametrize("reason", ["", "   ", None])
    def test_reason_is_required(self, space, requester, staff, reason):
        reservation = make_reservation(space, requester, RequestStatus.APPROVED)

        with pytest.raises(ValidationError) as exc:
            cancel_reservation(reservation, staff, reason)

        assert exc.value.detail == {"reason": [REASON_REQUIRED_MESSAGE]}
        self.assert_unchanged(reservation, RequestStatus.APPROVED)

    def test_already_cancelled(self, space, requester, staff):
        reservation = make_reservation(space, requester, RequestStatus.CANCELLED)

        with pytest.raises(ValidationError) as exc:
            cancel_reservation(reservation, staff, "Motivo")

        assert exc.value.detail == {"detail": [ALREADY_CANCELLED_MESSAGE]}
        self.assert_unchanged(reservation, RequestStatus.CANCELLED)

    @pytest.mark.parametrize(
        "status", [RequestStatus.REJECTED, RequestStatus.COMPLETED, RequestStatus.OVERDUE]
    )
    def test_status_not_cancellable(self, space, requester, staff, status):
        reservation = make_reservation(space, requester, status)

        with pytest.raises(ValidationError) as exc:
            cancel_reservation(reservation, staff, "Motivo")

        assert exc.value.detail == {"detail": [NOT_CANCELLABLE_MESSAGE]}
        self.assert_unchanged(reservation, status)

    def test_uses_the_current_status_in_the_database(self, space, requester, staff):
        """A stale in-memory instance cannot cancel a request that is already closed."""
        reservation = make_reservation(space, requester, RequestStatus.APPROVED)
        ServiceRequest.objects.filter(pk=reservation.service_request_id).update(
            status=RequestStatus.REJECTED
        )

        with pytest.raises(ValidationError):
            cancel_reservation(reservation, staff, "Motivo")

    @staticmethod
    def assert_unchanged(reservation, status):
        service_request = ServiceRequest.objects.get(pk=reservation.service_request_id)
        assert service_request.status == status
        assert service_request.closed_at is None
        assert not ServiceRequestHistory.objects.filter(request=service_request).exists()
        assert not Notification.objects.filter(service_request=service_request).exists()
