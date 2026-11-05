"""HU-27: the e-mails that failed in the last 24 hours get one more try per run."""

import datetime
from smtplib import SMTPException
from unittest import mock

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.core.models import User, UserType
from apps.notifications.models import EventType, Notification, NotificationStatus

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return User.objects.create_user(
        email="ana@unicesar.edu.co",
        institutional_id="1001",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


def make_notification(user, status=NotificationStatus.FAILED, hours_ago=1):
    notification = Notification.objects.create(
        user=user,
        event_type=EventType.REQUEST_APPROVED,
        recipient_email=user.email,
        subject="Solicitud aprobada",
        body="Hola",
        status=status,
        attempts=3 if status == NotificationStatus.FAILED else 0,
    )
    created_at = timezone.now() - datetime.timedelta(hours=hours_ago)
    Notification.objects.filter(pk=notification.pk).update(created_at=created_at)
    return notification


def test_a_recent_failure_is_sent(user):
    notification = make_notification(user)

    call_command("retry_failed_notifications")

    notification.refresh_from_db()
    assert notification.status == NotificationStatus.SENT
    assert notification.attempts == 4
    assert notification.sent_at is not None
    assert len(mail.outbox) == 1


def test_a_new_failure_tries_once_and_stays_failed(user):
    notification = make_notification(user)

    with mock.patch(
        "apps.notifications.services.send_mail", side_effect=SMTPException("down")
    ) as send:
        call_command("retry_failed_notifications")

    assert send.call_count == 1
    notification.refresh_from_db()
    assert notification.status == NotificationStatus.FAILED
    assert notification.attempts == 4
    assert notification.error_message == "SMTPException: down"


@pytest.mark.parametrize(
    ("status", "hours_ago"),
    [
        (NotificationStatus.FAILED, 25),  # too old
        (NotificationStatus.SENT, 1),
        (NotificationStatus.PENDING, 1),
        (NotificationStatus.NOT_SENT, 1),  # no template: there is no e-mail to send
    ],
)
def test_others_are_left_alone(user, status, hours_ago):
    make_notification(user, status=status, hours_ago=hours_ago)

    call_command("retry_failed_notifications")

    assert mail.outbox == []
