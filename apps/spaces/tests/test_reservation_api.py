"""HU-18 · Reserva de espacio (CA1-CA3)."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import (
    RequestStatus,
    RequestType,
    ServiceRequest,
    ServiceRequestHistory,
    User,
    UserType,
)
from apps.notifications.models import EventType, Notification
from apps.spaces.models import Space, SpaceReservation, SpaceSchedule, SpaceStatus
from apps.system_config.business_days import next_business_day

pytestmark = pytest.mark.django_db

URL = reverse("spaces:reservation-create")


def reservation_url():
    return URL


@pytest.fixture
def user():
    return User.objects.create_user(
        email="estudiante@unicesar.edu.co",
        institutional_id="3001",
        first_name="Juan",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


@pytest.fixture
def auth_client(user):
    api = APIClient()
    api.force_authenticate(user=user)
    return api


@pytest.fixture
def space():
    s = Space.objects.create(name="Sala de Lectura", capacity=8)
    for dow in range(7):
        SpaceSchedule.objects.create(
            space=s,
            day_of_week=dow,
            start_time="08:00",
            end_time="22:00",
            is_active=True,
        )
    return s


@pytest.fixture
def payload(space):
    # A week ahead on a weekend is not a business day, so move to the next one.
    future_date = next_business_day(timezone.localdate() + datetime.timedelta(days=7))
    return {
        "space": space.id,
        "date": future_date.isoformat(),
        "start_time": "10:00",
        "end_time": "11:00",
        "purpose": "Sesión de estudio",
        "estimated_attendees": 4,
    }


class TestCA1:
    def test_valid_request_is_pending_and_creates_reservation(
        self, auth_client, user, payload, space
    ):
        response = auth_client.post(reservation_url(), payload, format="json")

        assert response.status_code == 201
        body = response.json()
        assert body.get("valid") is True or body.get("status") == RequestStatus.PENDING

        # Confirma que se creó el ServiceRequest
        service_request = ServiceRequest.objects.get(
            requester=user,
            request_type=RequestType.SPACE_RESERVATION,
            status=RequestStatus.PENDING,
        )
        assert SpaceReservation.objects.get(service_request=service_request).space == space


class TestApprovalRule:
    """CU-18, postcondición: pendiente o confirmada según la regla del espacio."""

    def test_space_that_requires_approval_stays_pending(self, auth_client, user, payload):
        response = auth_client.post(reservation_url(), payload, format="json")

        assert response.status_code == 201
        assert response.json()["status"] == RequestStatus.PENDING
        service_request = ServiceRequest.objects.get(requester=user)
        history = ServiceRequestHistory.objects.get(request=service_request)
        assert history.new_status == RequestStatus.PENDING
        assert history.reason == "Solicitud creada por el usuario."
        events = Notification.objects.filter(service_request=service_request)
        assert list(events.values_list("event_type", flat=True)) == [EventType.REQUEST_CREATED]

    def test_space_without_approval_is_approved_at_once(self, auth_client, user, space, payload):
        space.requires_approval = False
        space.save()

        response = auth_client.post(reservation_url(), payload, format="json")

        assert response.status_code == 201
        body = response.json()
        assert body["status"] == RequestStatus.APPROVED
        assert body["status_display"] == "Aprobada"
        service_request = ServiceRequest.objects.get(requester=user)
        assert service_request.status == RequestStatus.APPROVED
        history = ServiceRequestHistory.objects.get(request=service_request)
        assert history.previous_status == ""
        assert history.new_status == RequestStatus.APPROVED
        assert history.changed_by == user
        assert history.reason == (
            "Solicitud creada por el usuario. "
            "Aprobada automáticamente: el espacio no requiere aprobación."
        )
        events = Notification.objects.filter(service_request=service_request)
        assert list(events.values_list("event_type", flat=True)) == [EventType.REQUEST_APPROVED]

    def test_approved_at_once_still_holds_its_time(self, auth_client, space, payload):
        space.requires_approval = False
        space.save()
        assert auth_client.post(reservation_url(), payload, format="json").status_code == 201

        response = auth_client.post(reservation_url(), payload, format="json")

        assert response.status_code == 409
        assert response.json()["error_code"] == "SCHEDULE_CONFLICT"

    def test_conflict_saves_nothing_even_without_approval(self, auth_client, space, payload):
        space.requires_approval = False
        space.save()
        payload["estimated_attendees"] = 15

        response = auth_client.post(reservation_url(), payload, format="json")

        assert response.status_code == 400
        assert not ServiceRequest.objects.exists()
        assert not Notification.objects.exists()


class TestCA2:
    def test_capacity_exceeded_returns_400(self, auth_client, space, payload):
        payload["estimated_attendees"] = 15
        response = auth_client.post(reservation_url(), payload, format="json")
        assert response.status_code == 400
        assert response.json().get("error_code") == "CAPACITY_EXCEEDED"


class TestCA3:
    def test_schedule_conflict_returns_409_with_alternatives(
        self, auth_client, user, payload, space
    ):
        # Create an existing reservation at the same time
        request = ServiceRequest.objects.create(
            requester=user,
            request_type=RequestType.SPACE_RESERVATION,
            status=RequestStatus.APPROVED,
        )
        SpaceReservation.objects.create(
            space=space,
            date=datetime.date.fromisoformat(payload["date"]),
            start_time=payload["start_time"],
            end_time=payload["end_time"],
            purpose="Ocupado",
            estimated_attendees=2,
            service_request=request,
        )

        response = auth_client.post(reservation_url(), payload, format="json")
        assert response.status_code == 409
        data = response.json()
        assert data.get("error_code") == "SCHEDULE_CONFLICT"
        assert "alternative_slots" in data
        assert isinstance(data.get("alternative_slots"), list)


class TestInactiveSpace:
    def test_create_reservation_inactive_space(self, auth_client, payload):
        space = Space.objects.get(id=payload["space"])
        space.status = SpaceStatus.INACTIVE
        space.save()
        response = auth_client.post(reservation_url(), payload, format="json")
        assert response.status_code == 400
        assert response.json().get("error_code") == "SPACE_INACTIVE"


class TestPastDate:
    def test_create_reservation_past_date(self, auth_client, payload):
        payload["date"] = (timezone.localdate() - datetime.timedelta(days=1)).isoformat()
        response = auth_client.post(reservation_url(), payload, format="json")
        assert response.status_code == 400
        assert response.json().get("error_code") == "PAST_DATE"


class TestOutOfSchedule:
    def test_create_reservation_out_of_schedule(self, auth_client, payload):
        payload["start_time"] = "23:00"
        payload["end_time"] = "23:30"
        response = auth_client.post(reservation_url(), payload, format="json")
        assert response.status_code == 400
        assert response.json().get("error_code") == "OUT_OF_SCHEDULE"
