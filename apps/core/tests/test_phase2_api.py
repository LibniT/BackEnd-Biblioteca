"""2.1.0, fase 2 · Asistencia a mano y permisos adicionales por persona."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.advisories.models import AdvisoryTopic
from apps.advisories.tests.conftest import make_appointment
from apps.core.models import AttendanceRecord, RequestStatus, Role, User, UserRole, UserType
from apps.core.rbac import NO_ROLE_MESSAGE
from apps.trainings.tests.conftest import make_user as make_staff

from .test_attendance_api import token_for
from .test_profile_api import client_for, make_user

pytestmark = pytest.mark.django_db


def manual_url(service_request_id):
    return reverse("core:attendance-manual", args=[service_request_id])


@pytest.fixture
def facilitator():
    return make_staff(
        "luis@unicesar.edu.co",
        role="facilitador",
        first_name="Luis",
        user_type=UserType.ADMINISTRATIVE,
    )


@pytest.fixture
def attendee():
    return make_user("ana@unicesar.edu.co", "1001", first_name="Ana", program="Derecho")


def advisory_starting(facilitator, requester, delta):
    start = timezone.localtime() + delta
    return make_appointment(
        requester,
        AdvisoryTopic.objects.create(name=f"Tema {delta}"),
        RequestStatus.APPROVED,
        day=start.date(),
        start=start.time().replace(microsecond=0),
        end=datetime.time(23, 59, 59),
        facilitator=facilitator,
    )


class TestManualAttendance:
    def test_someone_without_an_account(self, facilitator, attendee):
        session = advisory_starting(facilitator, attendee, -datetime.timedelta(hours=1))

        response = client_for(facilitator).post(
            manual_url(session.service_request_id),
            {"full_name": "Pedro Ruiz", "user_type": "STUDENT", "program": "Música"},
            format="json",
        )

        assert response.status_code == 201, response.json()
        body = response.json()
        assert (body["user_id"], body["full_name"], body["method"]) == (
            None,
            "PEDRO RUIZ",
            "MANUAL",
        )
        assert AttendanceRecord.objects.get().registered_by == facilitator

    def test_someone_with_an_account_counts_once(self, facilitator, attendee):
        session = advisory_starting(facilitator, attendee, -datetime.timedelta(hours=1))
        scanned = client_for(attendee).post(
            reverse("core:attendance-scan"),
            {"token": token_for(facilitator, session.service_request_id)},
            format="json",
        )
        assert scanned.json()["method"] == "QR"
        assert scanned.json()["user_type"] == UserType.STUDENT

        again = client_for(facilitator).post(
            manual_url(session.service_request_id), {"user": str(attendee.pk)}, format="json"
        )

        assert again.status_code == 200
        assert AttendanceRecord.objects.count() == 1

    def test_the_list_shows_id_type_and_method(self, facilitator, attendee):
        session = advisory_starting(facilitator, attendee, -datetime.timedelta(hours=1))
        client = client_for(facilitator)
        client.post(
            manual_url(session.service_request_id), {"user": str(attendee.pk)}, format="json"
        )

        rows = client.get(reverse("core:attendance-list", args=[session.service_request_id])).json()

        assert [(row["user_id"], row["user_type"], row["method"]) for row in rows] == [
            (str(attendee.pk), UserType.STUDENT, "MANUAL")
        ]

    def test_a_double_click_does_not_repeat_the_name(self, facilitator, attendee):
        session = advisory_starting(facilitator, attendee, -datetime.timedelta(hours=1))
        client = client_for(facilitator)
        url = manual_url(session.service_request_id)

        first = client.post(url, {"full_name": "Pedro  Ruiz"}, format="json")
        second = client.post(url, {"full_name": "pedro ruiz"}, format="json")

        assert (first.status_code, second.status_code) == (201, 200)
        assert AttendanceRecord.objects.count() == 1

    def test_a_name_or_an_account_is_needed(self, facilitator, attendee):
        session = advisory_starting(facilitator, attendee, -datetime.timedelta(hours=1))
        response = client_for(facilitator).post(
            manual_url(session.service_request_id), {}, format="json"
        )
        assert response.status_code == 400
        assert "full_name" in response.json()

    def test_not_before_the_session_starts(self, facilitator, attendee):
        session = advisory_starting(facilitator, attendee, datetime.timedelta(hours=2))
        response = client_for(facilitator).post(
            manual_url(session.service_request_id), {"full_name": "Pedro"}, format="json"
        )
        assert response.status_code == 400

    def test_only_who_manages_the_session(self, facilitator, attendee):
        session = advisory_starting(facilitator, attendee, -datetime.timedelta(hours=1))
        response = client_for(attendee).post(
            manual_url(session.service_request_id), {"full_name": "Pedro"}, format="json"
        )
        assert response.status_code == 403


class TestExtraPermissions:
    @pytest.fixture
    def admin(self):
        return make_staff("admin@unicesar.edu.co", role="administrador")

    def url(self, user):
        return reverse("core:user-extra-permissions", args=[user.pk])

    def test_they_add_to_the_roles(self, admin, facilitator):
        assert not facilitator.has_perm("portal.manage_home_photos")

        response = client_for(admin).put(
            self.url(facilitator),
            {"permissions": ["portal.manage_home_photos", "portal.manage_content"]},
            format="json",
        )

        assert response.status_code == 200, response.json()
        assert response.json() == {
            "permissions": ["portal.manage_content", "portal.manage_home_photos"]
        }
        # A fresh instance: has_perm() above cached the permissions of this one.
        fresh = User.objects.get(pk=facilitator.pk)
        access = client_for(fresh).get(reverse("core:my-access")).json()
        assert "portal.manage_home_photos" in access["permissions"]
        assert access["extra_permissions"] == ["portal.manage_content", "portal.manage_home_photos"]
        listed = client_for(admin).get(reverse("core:user-search"), {"search": "luis@"}).json()
        assert listed["results"][0]["extra_permissions"] == [
            "portal.manage_content",
            "portal.manage_home_photos",
        ]

    def test_an_empty_list_removes_them(self, admin, facilitator):
        client = client_for(admin)
        client.put(self.url(facilitator), {"permissions": ["portal.manage_content"]}, format="json")
        response = client.put(self.url(facilitator), {"permissions": []}, format="json")
        assert response.json() == {"permissions": []}

    def test_only_to_someone_with_a_role(self, admin, attendee):
        response = client_for(admin).put(
            self.url(attendee), {"permissions": ["portal.manage_content"]}, format="json"
        )
        assert response.status_code == 400
        assert response.json() == {"permissions": [NO_ROLE_MESSAGE]}

    def test_they_stop_counting_without_a_role(self, admin, facilitator):
        client_for(admin).put(
            self.url(facilitator), {"permissions": ["portal.manage_content"]}, format="json"
        )
        UserRole.objects.filter(user=facilitator).delete()
        facilitator.refresh_from_db()
        assert not facilitator.has_perm("portal.manage_content")

    def test_only_the_three_allowed(self, admin, facilitator):
        response = client_for(admin).put(
            self.url(facilitator), {"permissions": ["core.manage_roles"]}, format="json"
        )
        assert response.status_code == 400

    def test_requires_managing_roles(self, facilitator, attendee):
        response = client_for(facilitator).put(
            self.url(attendee), {"permissions": []}, format="json"
        )
        assert response.status_code == 403
        assert Role.objects.filter(code="administrador").exists()
