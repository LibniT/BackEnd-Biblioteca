"""HU-27 · CA2: reminders of approved services 3 days and 1 day before (decision 4)."""

import datetime
from unittest import mock

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.advisories.models import AdvisoryAppointment, AdvisoryTopic
from apps.core.models import (
    Modality,
    RequestStatus,
    RequestType,
    ServiceRequest,
    User,
    UserType,
)
from apps.notifications.models import EventType, Notification, NotificationStatus
from apps.spaces.models import Space, SpaceReservation
from apps.trainings.models import TrainingLine, TrainingRequest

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
        (73, RequestStatus.APPROVED),  # more than 3 days away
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


def test_three_days_and_one_day_before(user, space, django_capture_on_commit_callbacks):
    reservation = make_reservation(user, space, NOW + datetime.timedelta(hours=70))

    send_reminders(django_capture_on_commit_callbacks)
    send_reminders(django_capture_on_commit_callbacks)  # same window: nothing new
    assert Notification.objects.filter(event_type=EventType.REMINDER).count() == 1

    # Two days later the service is 22 hours away: the 1-day reminder goes out.
    later = NOW + datetime.timedelta(hours=48)
    with (
        mock.patch("django.utils.timezone.now", return_value=later),
        django_capture_on_commit_callbacks(execute=True),
    ):
        call_command("send_reminders")

    reminders = Notification.objects.filter(
        event_type=EventType.REMINDER, service_request=reservation.service_request
    )
    assert reminders.count() == 2


def test_requested_within_a_day_gets_one_reminder(user, space, django_capture_on_commit_callbacks):
    make_reservation(user, space, NOW + datetime.timedelta(hours=20))

    send_reminders(django_capture_on_commit_callbacks)
    send_reminders(django_capture_on_commit_callbacks)

    assert Notification.objects.filter(event_type=EventType.REMINDER).count() == 1


def test_advisories_and_trainings_are_reminded_too(user, django_capture_on_commit_callbacks):
    start = NOW + datetime.timedelta(hours=30)
    topic = AdvisoryTopic.objects.create(name="Normas APA")
    advisory_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.ADVISORY, status=RequestStatus.APPROVED
    )
    AdvisoryAppointment.objects.create(
        service_request=advisory_request,
        topic=topic,
        modality=Modality.IN_PERSON,
        need_description="Tesis",
        desired_date=start.date(),
        desired_time=start.time(),
        scheduled_date=start.date(),
        start_time=start.time(),
        end_time=(start + datetime.timedelta(hours=1)).time(),
    )
    training_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.TRAINING, status=RequestStatus.APPROVED
    )
    TrainingRequest.objects.create(
        service_request=training_request,
        training_line=TrainingLine.objects.create(name="Gestores bibliográficos"),
        modality=Modality.IN_PERSON,
        desired_date=start.date(),
        desired_time=start.time(),
        objective="Zotero",
        group_or_subject="Grupo 1",
        estimated_participants=22,
    )

    send_reminders(django_capture_on_commit_callbacks)

    subjects = sorted(email.subject for email in mail.outbox)
    assert subjects == [
        "Recordatorio: Asesoría: Normas APA el 21/10/2026",
        "Recordatorio: Capacitación: Gestores bibliográficos el 21/10/2026",
    ]
