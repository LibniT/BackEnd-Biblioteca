"""HU-27 · CA2: reminder of the approved reservations that start within 24 hours."""

import datetime
from unittest import mock

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.core.models import RequestStatus, RequestType, ServiceRequest, User, UserType
from apps.notifications.models import EventType, Notification, NotificationStatus
from apps.spaces.models import Space, SpaceReservation

pytestmark = pytest.mark.django_db

# Fixed "now": Monday 20 October 2026, 08:00 in Bogotá.
NOW = timezone.make_aware(datetime.datetime(2026, 10, 20, 8, 0))


@pytest.fixture
def user():
    return User.objects.create_user(
        email="ana@unicesar.edu.co",
        institutional_id="1001",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


@pytest.fixture
def space():
    return Space.objects.create(name="Sala de Juntas", capacity=12)


def make_reservation(user, space, start, status=RequestStatus.APPROVED):
    service_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=start.date(),
        start_time=start.time(),
        end_time=(start + datetime.timedelta(hours=1)).time(),
        purpose="Reunión del semillero",
        estimated_attendees=8,
    )


def send_reminders(django_capture_on_commit_callbacks):
    with (
        mock.patch("django.utils.timezone.now", return_value=NOW),
        django_capture_on_commit_callbacks(execute=True),
    ):
        call_command("send_reminders")


def test_reminds_an_approved_reservation_starting_within_24_hours(
    user, space, django_capture_on_commit_callbacks
):
    reservation = make_reservation(user, space, NOW + datetime.timedelta(hours=22))
    # A real approved reservation already has its other e-mails; they must not count.
    Notification.objects.create(
        user=user,
        service_request=reservation.service_request,
        event_type=EventType.REQUEST_APPROVED,
        recipient_email=user.email,
        subject="Aprobada",
        body="Aprobada",
        status=NotificationStatus.SENT,
    )

    send_reminders(django_capture_on_commit_callbacks)

    assert len(mail.outbox) == 1
    email = mail.outbox[0]
    assert email.to == ["ana@unicesar.edu.co"]
    assert email.subject == "Recordatorio: tu reserva de Sala de Juntas es el 21/10/2026"
    assert "de 06:00 a 07:00" in email.body
    notification = Notification.objects.get(event_type=EventType.REMINDER)
    assert notification.service_request == reservation.service_request


def test_the_reminder_is_not_repeated(user, space, django_capture_on_commit_callbacks):
    make_reservation(user, space, NOW + datetime.timedelta(hours=3))

    send_reminders(django_capture_on_commit_callbacks)
    send_reminders(django_capture_on_commit_callbacks)

    assert len(mail.outbox) == 1
    assert Notification.objects.count() == 1


@pytest.mark.parametrize(
    ("hours_from_now", "status"),
    [
        (3, RequestStatus.PENDING),  # not approved
        (3, RequestStatus.CANCELLED),
        (25, RequestStatus.APPROVED),  # more than 24 hours away
        (-1, RequestStatus.APPROVED),  # already started
    ],
)
def test_other_reservations_are_not_reminded(
    user, space, django_capture_on_commit_callbacks, hours_from_now, status
):
    make_reservation(user, space, NOW + datetime.timedelta(hours=hours_from_now), status)

    send_reminders(django_capture_on_commit_callbacks)

    assert mail.outbox == []
    assert not Notification.objects.exists()
