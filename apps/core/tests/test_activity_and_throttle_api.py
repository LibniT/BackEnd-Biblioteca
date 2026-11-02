"""«Mi actividad» and the login throttle."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import RequestStatus, RequestType, ServiceRequest, User, UserType
from apps.core.services import change_status

pytestmark = pytest.mark.django_db

ACTIVITY_URL = reverse("core:my-activity")


def make_user(email, **extra):
    return User.objects.create_user(
        email=email,
        institutional_id=email.split("@")[0],
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
        **extra,
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


class TestMyActivity:
    def test_status_changes_of_my_requests_newest_first(self):
        ana, staff, luis = (
            make_user("ana@unicesar.edu.co"),
            make_user("staff@unicesar.edu.co"),
            make_user("luis@unicesar.edu.co"),
        )
        mine = ServiceRequest.objects.create(
            requester=ana, request_type=RequestType.TRAINING, status=RequestStatus.PENDING
        )
        change_status(mine, ana, RequestStatus.PENDING, "Solicitud creada.")
        change_status(mine, staff, RequestStatus.APPROVED, "Aprobada.")
        theirs = ServiceRequest.objects.create(
            requester=luis, request_type=RequestType.TRAINING, status=RequestStatus.PENDING
        )
        change_status(theirs, luis, RequestStatus.CANCELLED, "No es mía.")

        body = client_for(ana).get(ACTIVITY_URL).json()

        assert body["count"] == 2
        latest = body["results"][0]
        assert latest["request_id"] == mine.pk
        assert (latest["new_status"], latest["reason"]) == (RequestStatus.APPROVED, "Aprobada.")
        assert latest["service"] == RequestType.TRAINING
        assert latest["service_label"] == "Capacitación"
        assert latest["changed_by"] == "Ana Pérez"

    def test_anonymous_is_401(self):
        assert APIClient().get(ACTIVITY_URL).status_code == 401


class TestLoginThrottle:
    def test_the_eleventh_attempt_in_a_minute_is_429(self):
        make_user("ana@unicesar.edu.co", password="Clave-segura-123")
        client = APIClient()
        url = reverse("core:token-obtain-pair")
        wrong = {"email": "ana@unicesar.edu.co", "password": "mala"}

        statuses = [client.post(url, wrong).status_code for _ in range(10)]
        blocked = client.post(url, {**wrong, "password": "Clave-segura-123"})

        assert statuses == [401] * 10
        assert blocked.status_code == 429

    def test_a_valid_login_returns_the_pair(self):
        make_user("ana@unicesar.edu.co", password="Clave-segura-123")

        response = APIClient().post(
            reverse("core:token-obtain-pair"),
            {"email": "ana@unicesar.edu.co", "password": "Clave-segura-123"},
        )

        assert response.status_code == 200
        assert {"access", "refresh"} <= set(response.json())
