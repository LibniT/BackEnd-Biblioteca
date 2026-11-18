"""The librarian approves (with a date), rejects or cancels advisory requests."""

import datetime

import pytest
from django.urls import reverse

from apps.core.models import Modality, RequestStatus, ServiceRequest
from apps.notifications.models import EventType, Notification

from .conftest import NEXT_MONDAY, client_for, make_appointment, make_user

pytestmark = pytest.mark.django_db

INBOX_URL = reverse("advisories:manage-appointment-list")


def url(appointment, action=None):
    if action is None:
        return reverse("advisories:manage-appointment-detail", args=[appointment.pk])
    return reverse(f"advisories:manage-appointment-{action}", args=[appointment.pk])


def status_of(appointment):
    return ServiceRequest.objects.get(pk=appointment.service_request_id).status


class TestPermissions:
    @pytest.mark.parametrize("who", ["student", "facilitator"])
    def test_only_the_administrator(self, request, who, topic, student):
        appointment = make_appointment(student, topic)
        client = client_for(request.getfixturevalue(who))

        assert client.get(INBOX_URL).status_code == 403
        assert client.post(url(appointment, "approve"), {}).status_code == 403


class TestInbox:
    def test_filters(self, admin_user, topic, student):
        pending = make_appointment(student, topic)
        make_appointment(student, topic, RequestStatus.APPROVED, day=NEXT_MONDAY)
        client = client_for(admin_user)

        rows = client.get(INBOX_URL, {"status": "PENDING"}).json()["results"]
        assert [row["id"] for row in rows] == [pending.pk]
        assert rows[0]["requester"]["email"] == "estudiante@unicesar.edu.co"
        assert client.get(INBOX_URL, {"search": "normas"}).json()["count"] == 2
        assert client.get(INBOX_URL, {"search": "nadie"}).json()["count"] == 0
        day = (NEXT_MONDAY + datetime.timedelta(days=1)).isoformat()
        assert client.get(INBOX_URL, {"from": day}).json()["count"] == 0

    def test_detail_has_the_history(self, admin_user, topic, student):
        appointment = make_appointment(student, topic)

        body = client_for(admin_user).get(url(appointment)).json()

        assert body["id"] == appointment.pk
        assert body["history"] == []


class TestApprove:
    def test_sets_date_hours_and_facilitator(
        self, admin_user, topic, student, django_capture_on_commit_callbacks
    ):
        appointment = make_appointment(student, topic)

        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(admin_user).post(
                url(appointment, "approve"),
                {"scheduled_date": NEXT_MONDAY.isoformat(), "start_time": "14:00"},
                format="json",
            )

        assert response.status_code == 200, response.json()
        body = response.json()
        assert body["status"] == RequestStatus.APPROVED
        # 60 minutes by default (advisory-duration-minutes) and the approver attends it.
        assert (body["start_time"], body["end_time"]) == ("14:00:00", "15:00:00")
        assert body["facilitator"] == admin_user.get_full_name()
        email = Notification.objects.get(event_type=EventType.REQUEST_APPROVED)
        assert email.user == student
        assert "14:00" in email.body and "15:00" in email.body

    def test_another_facilitator_and_end_time(self, admin_user, topic, student, facilitator):
        appointment = make_appointment(student, topic)

        response = client_for(admin_user).post(
            url(appointment, "approve"),
            {
                "scheduled_date": NEXT_MONDAY.isoformat(),
                "start_time": "08:00",
                "end_time": "09:30",
                "facilitator": str(facilitator.pk),
            },
            format="json",
        )

        assert response.status_code == 200
        appointment.refresh_from_db()
        assert appointment.facilitator == facilitator
        assert appointment.end_time == datetime.time(9, 30)

    def test_the_facilitator_cannot_attend_two_at_once(
        self, admin_user, topic, student, facilitator
    ):
        make_appointment(
            student,
            topic,
            RequestStatus.APPROVED,
            start=datetime.time(8),
            end=datetime.time(9),
            facilitator=facilitator,
        )
        appointment = make_appointment(student, topic)
        body = {
            "scheduled_date": NEXT_MONDAY.isoformat(),
            "start_time": "08:30",
            "facilitator": str(facilitator.pk),
        }

        clash = client_for(admin_user).post(url(appointment, "approve"), body, format="json")
        body["start_time"] = "09:00"
        after = client_for(admin_user).post(url(appointment, "approve"), body, format="json")

        assert clash.status_code == 400
        assert "otra asesoría" in str(clash.json())
        assert after.status_code == 200

    def test_the_facilitator_needs_the_role(self, admin_user, topic, student):
        appointment = make_appointment(student, topic)

        response = client_for(admin_user).post(
            url(appointment, "approve"),
            {
                "scheduled_date": NEXT_MONDAY.isoformat(),
                "start_time": "08:00",
                "facilitator": str(student.pk),
            },
            format="json",
        )

        assert response.status_code == 400
        assert "facilitator" in response.json()

    def test_virtual_needs_the_link(self, admin_user, topic, student):
        appointment = make_appointment(student, topic, modality=Modality.VIRTUAL)
        data = {"scheduled_date": NEXT_MONDAY.isoformat(), "start_time": "08:00"}
        client = client_for(admin_user)

        assert client.post(url(appointment, "approve"), data, format="json").status_code == 400
        data["virtual_link"] = "https://meet.example.com/abc"
        response = client.post(url(appointment, "approve"), data, format="json")
        assert response.json()["virtual_link"] == "https://meet.example.com/abc"

    def test_not_a_past_date(self, admin_user, topic, student):
        appointment = make_appointment(student, topic)

        response = client_for(admin_user).post(
            url(appointment, "approve"),
            {"scheduled_date": "2020-01-06", "start_time": "08:00"},
            format="json",
        )

        assert response.status_code == 400
        assert status_of(appointment) == RequestStatus.PENDING

    def test_only_pending(self, admin_user, topic, student):
        appointment = make_appointment(student, topic, RequestStatus.APPROVED)

        response = client_for(admin_user).post(
            url(appointment, "approve"),
            {"scheduled_date": NEXT_MONDAY.isoformat(), "start_time": "08:00"},
            format="json",
        )

        assert response.status_code == 409


class TestRejectAndCancel:
    def test_reject_needs_a_reason(self, admin_user, topic, student):
        appointment = make_appointment(student, topic)
        client = client_for(admin_user)

        assert client.post(url(appointment, "reject"), {}).status_code == 400
        response = client.post(url(appointment, "reject"), {"reason": "Sin cupo esa semana"})
        assert response.json()["status"] == RequestStatus.REJECTED
        assert Notification.objects.get(event_type=EventType.REQUEST_REJECTED).user == student

    def test_staff_cancel_at_any_time_with_a_reason(self, admin_user, topic, student):
        appointment = make_appointment(student, topic, RequestStatus.APPROVED)

        response = client_for(admin_user).post(
            url(appointment, "cancel"), {"reason": "La bibliotecóloga está incapacitada"}
        )

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.CANCELLED

    def test_someone_else_cannot_be_rejected_twice(self, admin_user, topic):
        appointment = make_appointment(make_user("x@unicesar.edu.co", "9200"), topic)
        client = client_for(admin_user)
        client.post(url(appointment, "reject"), {"reason": "No"})

        assert client.post(url(appointment, "reject"), {"reason": "No"}).status_code == 409
