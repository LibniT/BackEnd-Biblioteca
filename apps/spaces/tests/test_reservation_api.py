"""HU-18 · Reserva de espacio (CA1-CA3)."""

import datetime

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import RequestStatus, RequestType, ServiceRequest, User, UserType
from apps.spaces.models import Space, SpaceReservation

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
    return Space.objects.create(name="Sala de Lectura", capacity=8)


@pytest.fixture
def payload(space):
    return {
        "space": space.id,
        "date": datetime.date(2026, 10, 19).isoformat(),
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
        # Crear un bloque/reserva existente en el mismo rango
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
