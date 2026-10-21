"""HU-19 / HU-20 · Datos de demostración `seed_spaces_demo`."""

import datetime
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.core.models import (
    RequestStatus,
    RequestType,
    ServiceRequest,
    ServiceRequestHistory,
    User,
    UserRole,
)
from apps.notifications.models import EventType, Notification
from apps.notifications.services import notify
from apps.spaces.management.commands.seed_spaces_demo import DEMO_PASSWORD
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceSchedule
from apps.spaces.services import cancel_reservation

pytestmark = pytest.mark.django_db


def run(*args):
    out = StringIO()
    call_command("seed_spaces_demo", *args, stdout=out)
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
    output = run()

    # The demo script needs the ids and dates, which depend on the day it runs.
    for reservation in SpaceReservation.objects.select_related("space"):
        assert f"#{reservation.pk} · {reservation.space.name} · {reservation.date}" in output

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


# --- --reset ---------------------------------------------------------------------------


def demo_statuses():
    return sorted(
        SpaceReservation.objects.filter(
            service_request__requester__email="estudiante@unicesar.edu.co"
        ).values_list("service_request__status", flat=True)
    )


def make_reservation(requester, space, start, status=RequestStatus.APPROVED):
    service_request = ServiceRequest.objects.create(
        requester=requester, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=datetime.date.today() + datetime.timedelta(days=30),
        start_time=start,
        end_time=start.replace(hour=start.hour + 1),
        purpose="Reserva real",
        estimated_attendees=2,
    )


class TestReset:
    def consume_demo(self):
        """What a rehearsal leaves behind: decisions, new reservations, blocks, e-mails."""
        staff = User.objects.get(email="staff@unicesar.edu.co")
        student = User.objects.get(email="estudiante@unicesar.edu.co")
        for reservation in SpaceReservation.objects.all():
            cancel_reservation(reservation, staff, "Ensayo de la demo")
        hemeroteca = Space.objects.get(name="Hemeroteca")
        make_reservation(student, hemeroteca, datetime.time(9, 0), RequestStatus.PENDING)
        SpaceBlock.objects.create(
            space=hemeroteca,
            start_date=datetime.date.today(),
            end_date=datetime.date.today(),
            reason="Bloqueo del ensayo",
            created_by=staff,
        )

    def test_restores_the_demo_reservations_and_block(self):
        run()
        self.consume_demo()
        assert set(demo_statuses()) == {RequestStatus.CANCELLED, RequestStatus.PENDING}

        output = run("--reset")

        assert demo_statuses() == [
            RequestStatus.APPROVED,
            RequestStatus.PENDING,
            RequestStatus.PENDING,
        ]
        assert SpaceBlock.objects.count() == 1
        assert SpaceBlock.objects.get().reason.endswith("(datos de demostración).")
        assert not Notification.objects.exists()
        assert "Reset: 4 reservas" in output
        # Spaces, users and roles are kept, not recreated.
        assert Space.objects.count() == 3
        assert "Usuarios: 0 creados, 3 ya existían" in output

    def test_never_touches_real_data(self):
        run()
        real_user = User.objects.create_user(
            email="docente@unicesar.edu.co", institutional_id="5005", first_name="Real"
        )
        space = Space.objects.get(name="Sala de Juntas")
        real_reservation = make_reservation(real_user, space, datetime.time(15, 0))
        notify(EventType.REQUEST_CREATED, real_user, {}, real_reservation.service_request)
        real_block = SpaceBlock.objects.create(
            space=space,
            start_date=datetime.date.today(),
            end_date=datetime.date.today(),
            reason="Evento real",
            created_by=real_user,
        )

        run("--reset")

        assert SpaceReservation.objects.filter(pk=real_reservation.pk).exists()
        assert Notification.objects.filter(user=real_user).count() == 1
        assert SpaceBlock.objects.filter(pk=real_block.pk).exists()

    def test_demo_email_with_another_password_is_not_demo(self):
        """An account that kept its own password (it existed before the seed) is real."""
        real_admin = User.objects.create_user(
            email="admin@unicesar.edu.co",
            password="clave-real",
            institutional_id="9001",
            first_name="Admin",
        )
        run()
        reservation = make_reservation(
            real_admin, Space.objects.get(name="Biblioteca"), datetime.time(15, 0)
        )

        output = run("--reset")

        assert SpaceReservation.objects.filter(pk=reservation.pk).exists()
        reset_line = next(line for line in output.splitlines() if line.startswith("Reset:"))
        assert "admin@unicesar.edu.co" not in reset_line

    def test_reset_also_requires_debug(self, settings):
        run()
        settings.DEBUG = False

        with pytest.raises(CommandError):
            run("--reset")
        assert SpaceReservation.objects.count() == 3
