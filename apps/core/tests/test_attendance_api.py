"""Decision 7 · attendance with a QR code at the end of advisories and trainings."""

import datetime

import pytest
from django.core import signing
from django.urls import reverse
from django.utils import timezone

from apps.advisories.models import AdvisoryTopic
from apps.advisories.tests.conftest import make_appointment
from apps.core.attendance import SALT
from apps.core.models import AttendanceRecord, RequestStatus, UserType
from apps.trainings.tests.conftest import make_training
from apps.trainings.tests.conftest import make_user as make_training_user

from .test_profile_api import client_for, make_user

pytestmark = pytest.mark.django_db

SCAN_URL = reverse("core:attendance-scan")


def qr_url(service_request_id):
    return reverse("core:attendance-qr", args=[service_request_id])


def list_url(service_request_id):
    return reverse("core:attendance-list", args=[service_request_id])


@pytest.fixture
def facilitator():
    return make_training_user("luis@unicesar.edu.co", role="facilitador", first_name="Luis")


@pytest.fixture
def attendee():
    return make_user(
        "ana@unicesar.edu.co", "1001", first_name="Ana María", program="Derecho", semester="6"
    )


@pytest.fixture
def advisory(facilitator, attendee):
    """An approved advisory that started an hour ago."""
    started = timezone.localtime() - datetime.timedelta(hours=1)
    return make_appointment(
        attendee,
        AdvisoryTopic.objects.create(name="Normas APA"),
        RequestStatus.APPROVED,
        day=started.date(),
        start=started.time().replace(microsecond=0),
        end=datetime.time(23, 59, 59),
        facilitator=facilitator,
    )


def token_for(user, service_request_id):
    return client_for(user).get(qr_url(service_request_id)).json()["token"]


class TestQR:
    def test_the_facilitator_gets_the_token_and_its_window(self, facilitator, advisory):
        body = client_for(facilitator).get(qr_url(advisory.service_request_id)).json()

        assert signing.loads(body["token"], salt=SALT) == {"r": advisory.service_request_id}
        valid_from = datetime.datetime.fromisoformat(body["valid_from"])
        valid_until = datetime.datetime.fromisoformat(body["valid_until"])
        assert valid_until - valid_from == datetime.timedelta(hours=4)

    def test_others_cannot(self, attendee, advisory):
        assert client_for(attendee).get(qr_url(advisory.service_request_id)).status_code == 403

    def test_a_pending_session_has_no_qr(self, facilitator, attendee):
        pending = make_appointment(attendee, AdvisoryTopic.objects.create(name="APA"))
        assert client_for(facilitator).get(qr_url(pending.service_request_id)).status_code == 404

    def test_trainings_staff_get_the_qr_of_a_training(self, facilitator, attendee):
        # The facilitator role has trainings.manage_requests.
        training = make_training(attendee, status=RequestStatus.APPROVED)
        response = client_for(facilitator).get(qr_url(training.service_request_id))
        assert response.status_code == 200


class TestScan:
    def test_records_name_program_and_semester_once(self, facilitator, attendee, advisory):
        token = token_for(facilitator, advisory.service_request_id)
        client = client_for(attendee)

        first = client.post(SCAN_URL, {"token": token})
        second = client.post(SCAN_URL, {"token": token})

        assert first.status_code == 201
        assert second.status_code == 200
        assert first.json()["full_name"] == "ANA MARÍA PÉREZ"
        assert (first.json()["program"], first.json()["semester"]) == ("Derecho", "6")
        assert AttendanceRecord.objects.count() == 1
        rows = client_for(facilitator).get(list_url(advisory.service_request_id)).json()
        assert [row["full_name"] for row in rows] == ["ANA MARÍA PÉREZ"]

    def test_a_forged_token_is_400(self, attendee):
        response = client_for(attendee).post(SCAN_URL, {"token": "abc:def"})
        assert response.status_code == 400

    def test_not_after_four_hours(self, facilitator, attendee, advisory, monkeypatch):
        token = token_for(facilitator, advisory.service_request_id)
        later = timezone.now() + datetime.timedelta(hours=4)
        monkeypatch.setattr(timezone, "now", lambda: later)

        response = client_for(attendee).post(SCAN_URL, {"token": token})

        assert response.status_code == 400
        assert not AttendanceRecord.objects.exists()

    def test_not_before_the_session_starts(self, facilitator, attendee):
        future = make_appointment(
            attendee,
            AdvisoryTopic.objects.create(name="APA"),
            RequestStatus.APPROVED,
            day=timezone.localdate() + datetime.timedelta(days=7),
            facilitator=facilitator,
        )
        token = token_for(facilitator, future.service_request_id)

        assert client_for(attendee).post(SCAN_URL, {"token": token}).status_code == 400

    def test_anyone_with_an_account_can_scan(self, facilitator, advisory):
        teacher = make_user("doc@unicesar.edu.co", "2002", user_type=UserType.TEACHER)
        token = token_for(facilitator, advisory.service_request_id)

        assert client_for(teacher).post(SCAN_URL, {"token": token}).status_code == 201

    def test_anonymous_cannot(self, api_client):
        assert api_client.post(SCAN_URL, {"token": "x"}).status_code == 401
