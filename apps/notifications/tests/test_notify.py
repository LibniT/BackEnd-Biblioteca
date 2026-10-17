"""notify(): the single entry point other modules call to notify a user."""

import logging

import pytest

from apps.core.models import User, UserType
from apps.notifications.models import EventType
from apps.notifications.services import notify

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


def test_known_event_is_logged(user, caplog):
    with caplog.at_level(logging.INFO, logger="apps.notifications.services"):
        notify(EventType.REQUEST_APPROVED, user, {"request_id": 7})

    assert "REQUEST_APPROVED" in caplog.text
    assert "ana@unicesar.edu.co" in caplog.text
    assert "'request_id': 7" in caplog.text


def test_unknown_event_is_logged_and_never_raises(user, caplog):
    notify("NOT_AN_EVENT", user)

    assert "Unknown notification event 'NOT_AN_EVENT'" in caplog.text


def test_unexpected_error_is_logged_with_traceback_and_never_raises(caplog):
    notify(EventType.REQUEST_APPROVED, None)  # pyright: ignore[reportArgumentType]  # no .email

    assert "Could not notify" in caplog.text
    assert caplog.records[-1].exc_info is not None
