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
    # With it the facilitator asks for the attendance QR.
    assert body["appointments"][0]["request_id"] == mine.service_request_id
    assert body["appointments"][0]["facilitator_id"] == str(facilitator.pk)
    detail = client_for(facilitator).get(reverse("advisories:agenda-appointment", args=[mine.pk]))
    assert detail.json()["requester_email"] == "estudiante@unicesar.edu.co"
    assert detail.json()["request_id"] == mine.service_request_id


class TestRecord:
    def test_attendance_and_notes_without_a_rating(self, facilitator, student, topic):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, day=YESTERDAY, facilitator=facilitator
        )

        response = client_for(facilitator).post(
            record_url(appointment),
            {"attended": True, "quality_rating": 5, "result": "Se revisaron las citas."},
            format="json",
        )

        assert response.status_code == 200, response.json()
        # The facilitator does not rate: the requester does.
        assert response.json()["quality_rating"] is None
        assert response.json()["result"] == "Se revisaron las citas."
        assert ServiceRequest.objects.get(pk=appointment.service_request_id).status == (
            RequestStatus.COMPLETED
        )

    def test_a_no_show_is_only_recorded(self, facilitator, student, topic):
        appointment = make_appointment(
            student, topic, RequestStatus.APPROVED, day=YESTERDAY, facilitator=facilitator
        )

        response = client_for(facilitator).post(
            record_url(appointment), {"attended": False}, format="json"
        )

        assert response.status_code == 200
        assert response.json()["attended"] is False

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
