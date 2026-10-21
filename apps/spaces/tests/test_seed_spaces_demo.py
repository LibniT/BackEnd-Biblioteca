"""HU-19 / HU-20 · Datos de demostración `seed_spaces_demo`."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.core.models import (
    RequestStatus,
    ServiceRequest,
    ServiceRequestHistory,
    User,
    UserRole,
)
from apps.notifications.models import Notification
from apps.spaces.management.commands.seed_spaces_demo import DEMO_PASSWORD
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceSchedule

pytestmark = pytest.mark.django_db


def run():
    out = StringIO()
    call_command("seed_spaces_demo", stdout=out)
    return out.getvalue()


@pytest.fixture(autouse=True)
def debug(settings):
    settings.DEBUG = True


def snapshot():
    return {
        model.__name__: model.objects.count()
        for model in (
            Space,
            SpaceSchedule,
            User,
            UserRole,
            ServiceRequest,
            SpaceReservation,
            ServiceRequestHistory,
            SpaceBlock,
        )
    }


def test_creates_the_demo_data():
    run()

    assert set(Space.objects.values_list("name", flat=True)) == {
        "Biblioteca",
        "Sala de Juntas",
        "Hemeroteca",
    }
    assert SpaceSchedule.objects.count() == 3 * 6
    staff = User.objects.get(email="staff@unicesar.edu.co")
    assert staff.check_password(DEMO_PASSWORD)
    assert staff.get_role_names() == {"Personal de espacios"}
    assert User.objects.get(email="admin@unicesar.edu.co").has_perm("spaces.manage_reservations")
    statuses = sorted(SpaceReservation.objects.values_list("service_request__status", flat=True))
    assert statuses == [RequestStatus.APPROVED, RequestStatus.PENDING, RequestStatus.PENDING]
    for reservation in SpaceReservation.objects.all():
        assert reservation.date.weekday() < 5
        assert reservation.service_request.history.exists()
    assert SpaceBlock.objects.get().space.name == "Hemeroteca"
    # Demo data never sends e-mails.
    assert not Notification.objects.exists()


def test_running_twice_does_not_duplicate():
    run()
    first = snapshot()

    output = run()

    assert snapshot() == first
    assert "0 creados" in output


def test_existing_user_keeps_their_password():
    User.objects.create_user(
        email="admin@unicesar.edu.co",
        password="otra-clave",
        institutional_id="9001",
        first_name="Admin",
        last_name="Real",
    )

    run()

    assert User.objects.get(email="admin@unicesar.edu.co").check_password("otra-clave")


def test_refuses_to_run_without_debug(settings):
    settings.DEBUG = False

    with pytest.raises(CommandError):
        run()
    assert not Space.objects.exists()
