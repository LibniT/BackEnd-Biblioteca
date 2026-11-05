"""HU-27 · notify(): e-mails built from the configured templates, with retries."""

import logging
from smtplib import SMTPException
from unittest import mock

import pytest
from django.core import mail
from django.db import connection, transaction

from apps.core.models import RequestStatus, RequestType, ServiceRequest, User, UserType
from apps.notifications.models import (
    EventType,
    Notification,
    NotificationStatus,
    NotificationTemplate,
)
from apps.notifications.services import MAX_ATTEMPTS, notify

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


@pytest.fixture
def reservation(user):
    return ServiceRequest.objects.create(
        requester=user, request_type=RequestType.SPACE_RESERVATION, status=RequestStatus.PENDING
    )


@pytest.fixture
def on_commit(django_capture_on_commit_callbacks):
    """`with on_commit():` runs, on exit, the sending notify() leaves for after the commit."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


class TestSendsTheConfiguredTemplate:
    """CA1: each request event sends an e-mail with its configured template."""

    @pytest.mark.parametrize(
        ("event", "subject"),
        [
            (EventType.REQUEST_CREATED, "Recibimos tu solicitud #{pk}"),
            (EventType.REQUEST_APPROVED, "Tu solicitud #{pk} fue aprobada"),
            (EventType.REQUEST_REJECTED, "Tu solicitud #{pk} fue rechazada"),
            (EventType.REQUEST_MODIFIED, "Tu solicitud #{pk} fue modificada"),
            (EventType.REQUEST_CANCELLED, "Tu solicitud #{pk} fue cancelada"),
        ],
    )
    def test_request_events(self, user, reservation, event, subject, on_commit):
        with on_commit():
            notify(event, user, service_request=reservation)
            assert mail.outbox == []  # sent only once the caller's transaction commits

        assert len(mail.outbox) == 1
        email = mail.outbox[0]
        assert email.to == ["ana@unicesar.edu.co"]
        assert email.subject == subject.format(pk=reservation.pk)
        assert email.body.startswith("Hola Ana,")
        assert "Reserva de espacio" in email.body
        notification = Notification.objects.get()
        assert notification.event_type == event
        assert notification.status == NotificationStatus.SENT
        assert notification.attempts == 1
        assert notification.sent_at is not None

    def test_request_type_template_wins_over_the_generic_one(self, user, on_commit):
        training = ServiceRequest.objects.create(
            requester=user, request_type=RequestType.TRAINING, status=RequestStatus.PENDING
        )

        with on_commit():
            notify(EventType.REQUEST_CREATED, user, {"training_line": "Scopus"}, training)

        assert mail.outbox[0].subject == "Recibimos tu solicitud de capacitación"
        assert "«Scopus»" in mail.outbox[0].body

    def test_without_an_active_template_only_the_bell_is_notified(
        self, user, reservation, caplog, on_commit
    ):
        NotificationTemplate.objects.filter(event_type=EventType.REQUEST_APPROVED).update(
            is_active=False
        )
        reservation.status = RequestStatus.APPROVED
        reservation.save()

        with on_commit():
            notify(EventType.REQUEST_APPROVED, user, service_request=reservation)

        assert mail.outbox == []
        notification = Notification.objects.get()
        assert notification.status == NotificationStatus.NOT_SENT
        assert notification.template is None
        assert notification.subject == "Solicitud aprobada"
        assert notification.body == (f"Solicitud #{reservation.pk} (Reserva de espacio): Aprobada.")
        assert "No active template for REQUEST_APPROVED" in caplog.text

    def test_generic_notice_without_a_request(self, user, on_commit):
        NotificationTemplate.objects.filter(event_type=EventType.REQUEST_APPROVED).update(
            is_active=False
        )

        with on_commit():
            notify(EventType.REQUEST_APPROVED, user)

        assert Notification.objects.get().body == "Solicitud aprobada."

    def test_line_breaks_in_the_subject_are_removed(self, user, on_commit):
        NotificationTemplate.objects.filter(
            event_type=EventType.REQUEST_CREATED, request_type=""
        ).update(subject="Hola\n{first_name}")

        with on_commit():
            notify(EventType.REQUEST_CREATED, user)

        assert mail.outbox[0].subject == "Hola Ana"
        assert Notification.objects.get().status == NotificationStatus.SENT

    def test_a_rolled_back_operation_sends_nothing(self, user, on_commit):
        with on_commit(), pytest.raises(RuntimeError), transaction.atomic():
            notify(EventType.REQUEST_CREATED, user)
            raise RuntimeError

        assert mail.outbox == []


class TestRetries:
    """CA3: a failed delivery is recorded and retried."""

    def test_transient_failure_is_retried_until_sent(self, user, on_commit):
        with (
            mock.patch(
                "apps.notifications.services.send_mail", side_effect=[SMTPException("timeout"), 1]
            ) as send_mail,
            on_commit(),
        ):
            notify(EventType.REQUEST_CREATED, user)

        assert send_mail.call_count == 2
        notification = Notification.objects.get()
        assert notification.status == NotificationStatus.SENT
        assert notification.attempts == 2
        assert notification.error_message == "SMTPException: timeout"

    def test_persistent_failure_ends_failed_without_breaking_the_caller(
        self, user, caplog, on_commit
    ):
        with (
            mock.patch(
                "apps.notifications.services.send_mail", side_effect=SMTPException("refused")
            ) as send_mail,
            on_commit(),
        ):
            notify(EventType.REQUEST_CREATED, user)  # must not raise

        assert send_mail.call_count == MAX_ATTEMPTS == 3
        notification = Notification.objects.get()
        assert notification.status == NotificationStatus.FAILED
        assert notification.attempts == 3
        assert notification.sent_at is None
        assert notification.error_message == "SMTPException: refused"
        assert "failed after 3 attempts" in caplog.text


class TestNeverRaises:
    def test_unknown_event_is_logged_and_ignored(self, user, caplog):
        notify("NOT_AN_EVENT", user)

        assert "Unknown notification event 'NOT_AN_EVENT'" in caplog.text
        assert not Notification.objects.exists()

    def test_a_database_error_does_not_break_the_callers_transaction(self, user):
        def failing_query(**fields):
            # A real SQL error: without a savepoint PostgreSQL aborts the whole transaction.
            with connection.cursor() as cursor:
                cursor.execute("SELECT * FROM table_that_does_not_exist")

        with transaction.atomic():
            with mock.patch.object(Notification.objects, "create", side_effect=failing_query):
                notify(EventType.REQUEST_CREATED, user)

            assert User.objects.count() == 1  # the caller can keep using the transaction

    def test_unexpected_error_is_logged_with_traceback(self, caplog):
        with caplog.at_level(logging.ERROR):
            notify(EventType.REQUEST_APPROVED, None)  # pyright: ignore[reportArgumentType]

        assert "Could not notify" in caplog.text
        assert caplog.records[-1].exc_info is not None
