"""HU-15 · The facilitator's agenda and the record of attendance and quality."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import RequestStatus, ServiceRequest

from .conftest import NEXT_MONDAY, client_for, make_appointment

pytestmark = pytest.mark.django_db

AGENDA_URL = reverse("advisories:agenda")
YESTERDAY = timezone.localdate() - datetime.timedelta(days=1)


def record_url(appointment):
    return reverse("advisories:agenda-record", args=[appointment.pk])


def test_week_shows_only_what_the_facilitator_attends(facilitator, admin_user, student, topic):
    mine = make_appointment(student, topic, RequestStatus.APPROVED, facilitator=facilitator)
    make_appointment(student, topic, RequestStatus.APPROVED, facilitator=admin_user)
    make_appointment(student, topic, RequestStatus.PENDING)

    body = client_for(facilitator).get(AGENDA_URL, {"view": "week", "date": NEXT_MONDAY}).json()

    assert [row["id"] for row in body["appointments"]] == [mine.pk]
    detail = client_for(facilitator).get(reverse("advisories:agenda-appointment", args=[mine.pk]))
    assert detail.json()["requester_email"] == "estudiante@unicesar.edu.co"


class TestRecord:
    def test_attendance_and_rating(self, facilitator, student, topic):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, day=YESTERDAY, facilitator=facilitator
        )

        response = client_for(facilitator).post(
            record_url(appointment),
            {"attended": True, "quality_rating": 5, "result": "Se revisaron las citas."},
            format="json",
        )

        assert response.status_code == 200, response.json()
        assert response.json()["quality_rating"] == 5
        assert ServiceRequest.objects.get(pk=appointment.service_request_id).status == (
            RequestStatus.COMPLETED
        )

    def test_rating_is_required_when_attended(self, facilitator, student, topic):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, day=YESTERDAY, facilitator=facilitator
        )

        response = client_for(facilitator).post(
            record_url(appointment), {"attended": True}, format="json"
        )

        assert response.status_code == 400
        assert "quality_rating" in response.json()

    @pytest.mark.parametrize("rating", [0, 6])
    def test_rating_from_1_to_5(self, facilitator, student, topic, rating):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, day=YESTERDAY, facilitator=facilitator
        )

        response = client_for(facilitator).post(
            record_url(appointment), {"attended": True, "quality_rating": rating}, format="json"
        )

        assert response.status_code == 400

    def test_a_no_show_is_only_recorded(self, facilitator, student, topic):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, day=YESTERDAY, facilitator=facilitator
        )

        response = client_for(facilitator).post(
            record_url(appointment), {"attended": False, "quality_rating": 3}, format="json"
        )

        assert response.status_code == 200
        assert response.json()["attended"] is False
        assert response.json()["quality_rating"] is None

    def test_not_before_it_starts(self, facilitator, student, topic):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, facilitator=facilitator
        )

        response = client_for(facilitator).post(
            record_url(appointment), {"attended": False}, format="json"
        )

        assert response.status_code == 400

    def test_only_the_facilitator_who_attends_it(self, facilitator, admin_user, student, topic):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, day=YESTERDAY, facilitator=admin_user
        )

        response = client_for(facilitator).post(
            record_url(appointment), {"attended": False}, format="json"
        )

        assert response.status_code == 404
