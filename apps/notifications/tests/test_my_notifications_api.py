"""The user's bell: their own notifications, the unread count and marking them read."""

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import RequestType, ServiceRequest, User, UserType
from apps.notifications.models import EventType, Notification, NotificationStatus

pytestmark = pytest.mark.django_db

LIST_URL = reverse("notifications:my-notification-list")
READ_ALL_URL = reverse("notifications:my-notification-read-all")


def make_user(email):
    return User.objects.create_user(
        email=email,
        institutional_id=email.split("@")[0],
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_notification(user, subject="Tu solicitud #1 fue aprobada", **extra):
    return Notification.objects.create(
        user=user,
        event_type=EventType.REQUEST_APPROVED,
        recipient_email=user.email,
        subject=subject,
        body="Hola",
        **extra,
    )


@pytest.fixture
def ana():
    return make_user("ana@unicesar.edu.co")


@pytest.fixture
def luis():
    return make_user("luis@unicesar.edu.co")


def read_url(notification):
    return reverse("notifications:my-notification-read", args=[notification.pk])


class TestList:
    def test_only_my_notifications_newest_first(self, ana, luis):
        first = make_notification(ana, "Primera")
        second = make_notification(ana, "Segunda")
        make_notification(luis, "De Luis")

        body = client_for(ana).get(LIST_URL).json()

        assert [row["id"] for row in body["results"]] == [second.pk, first.pk]
        assert body["unread_count"] == 2
        row = body["results"][0]
        assert row["event_label"] == "Solicitud aprobada"
        assert row["is_read"] is False

    def test_shows_the_e_mail_status_and_the_service(self, ana):
        loan = ServiceRequest.objects.create(requester=ana, request_type=RequestType.TABLET_LOAN)
        make_notification(
            ana, service_request=loan, status=NotificationStatus.SENT, sent_at=timezone.now()
        )
        make_notification(ana, status=NotificationStatus.NOT_SENT)

        rows = client_for(ana).get(LIST_URL).json()["results"]

        assert [(r["request_type"], r["status"], r["status_display"]) for r in rows] == [
            (None, "NOT_SENT", "Sin correo"),
            ("TABLET_LOAN", "SENT", "Enviada"),
        ]
        assert rows[0]["sent_at"] is None
        assert rows[1]["sent_at"] is not None

    def test_queries_do_not_grow_with_rows(self, ana, django_assert_num_queries):
        for _ in range(5):
            advisory = ServiceRequest.objects.create(
                requester=ana, request_type=RequestType.ADVISORY
            )
            make_notification(ana, service_request=advisory)
        client = client_for(ana)

        with django_assert_num_queries(3):  # count, page, unread_count
            client.get(LIST_URL)

    def test_empty(self, ana):
        body = client_for(ana).get(LIST_URL).json()
        assert (body["count"], body["unread_count"]) == (0, 0)

    def test_unread_filter(self, ana):
        make_notification(ana, "Leída")
        client_for(ana).post(read_url(Notification.objects.get(subject="Leída")))
        make_notification(ana, "Nueva")

        body = client_for(ana).get(LIST_URL, {"unread": "true"}).json()

        assert [row["subject"] for row in body["results"]] == ["Nueva"]

    def test_anonymous_is_401(self):
        assert APIClient().get(LIST_URL).status_code == 401


class TestMarkRead:
    def test_mark_one_keeps_the_first_date(self, ana):
        notification = make_notification(ana)
        client = client_for(ana)

        first = client.post(read_url(notification)).json()["read_at"]
        second = client.post(read_url(notification)).json()

        assert second["read_at"] == first
        assert second["is_read"] is True
        assert client.get(LIST_URL).json()["unread_count"] == 0

    def test_someone_elses_is_404(self, ana, luis):
        notification = make_notification(luis)

        assert client_for(ana).post(read_url(notification)).status_code == 404
        notification.refresh_from_db()
        assert notification.read_at is None

    def test_read_all_touches_only_mine(self, ana, luis):
        make_notification(ana)
        make_notification(ana)
        other = make_notification(luis)

        assert client_for(ana).post(READ_ALL_URL).json() == {"updated": 2}
        other.refresh_from_db()
        assert other.read_at is None
        assert client_for(ana).post(READ_ALL_URL).json() == {"updated": 0}


def test_the_templates_stay_restricted(ana):
    assert client_for(ana).get(reverse("notifications:template-list")).status_code == 403
