"""HU-20 · Bloquear espacios por franja, día o rango de fechas."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import (
    RequestStatus,
    RequestType,
    Role,
    ServiceRequest,
    ServiceRequestHistory,
    User,
    UserRole,
    UserType,
)
from apps.notifications.models import EventType, Notification
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceStatus
from apps.spaces.selectors import affected_reservations
from apps.spaces.services import create_space_block, find_conflicts

pytestmark = pytest.mark.django_db

URL = reverse("spaces:block-create")
DAY = datetime.date.today() + datetime.timedelta(days=10)
NEXT_DAY = DAY + datetime.timedelta(days=1)


def time(value):
    return datetime.time.fromisoformat(value)


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def staff():
    user = make_user(
        "staff@unicesar.edu.co", "9002", first_name="Personal", user_type=UserType.ADMINISTRATIVE
    )
    UserRole.objects.create(user=user, role=Role.objects.get(name="Personal de espacios"))
    return user


@pytest.fixture
def staff_client(staff):
    return client_for(staff)


@pytest.fixture
def student():
    return make_user("ana@unicesar.edu.co", "1001")


@pytest.fixture
def space():
    return Space.objects.create(name="Sala de Juntas", capacity=10)


def make_reservation(space, requester, day=DAY, start="09:00", end="11:00", status=None):
    service_request = ServiceRequest.objects.create(
        requester=requester,
        request_type=RequestType.SPACE_RESERVATION,
        status=status or RequestStatus.APPROVED,
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=day,
        start_time=time(start),
        end_time=time(end),
        purpose="Reunión",
        estimated_attendees=4,
    )


def payload(space, **extra):
    body = {
        "space": space.pk,
        "start_date": DAY.isoformat(),
        "end_date": DAY.isoformat(),
        "reason": "Mantenimiento del aire acondicionado",
    }
    body.update(extra)
    return body


def status_of(reservation):
    return ServiceRequest.objects.get(pk=reservation.service_request_id).status


# --- Permissions -----------------------------------------------------------------------


class TestPermissions:
    def test_anonymous_gets_401(self, api_client, space):
        assert api_client.post(URL, payload(space), format="json").status_code == 401

    def test_user_without_permission_gets_403(self, student, space):
        response = client_for(student).post(URL, payload(space), format="json")

        assert response.status_code == 403
        assert not SpaceBlock.objects.exists()

    def test_staff_gets_201_or_409(self, staff_client, student, space):
        assert staff_client.post(URL, payload(space), format="json").status_code == 201
        make_reservation(space, student, day=NEXT_DAY)
        response = staff_client.post(
            URL,
            payload(space, start_date=NEXT_DAY.isoformat(), end_date=NEXT_DAY.isoformat()),
            format="json",
        )
        assert response.status_code == 409


# --- Validation (400) ------------------------------------------------------------------


class TestValidation:
    @pytest.mark.parametrize(
        ("extra", "field", "message"),
        [
            ({"reason": ""}, "reason", "El motivo del bloqueo es obligatorio."),
            ({"reason": "   "}, "reason", "El motivo del bloqueo es obligatorio."),
            (
                {"end_date": (DAY - datetime.timedelta(days=1)).isoformat()},
                "end_date",
                "La fecha de fin no puede ser anterior a la fecha de inicio.",
            ),
            (
                {"start_time": "10:00", "end_time": "10:00"},
                "end_time",
                "La hora de fin debe ser posterior a la hora de inicio.",
            ),
            (
                {"start_time": "12:00", "end_time": "08:00"},
                "end_time",
                "La hora de fin debe ser posterior a la hora de inicio.",
            ),
            (
                {"start_time": "10:00"},
                "end_time",
                "Envía la hora de inicio y la de fin, o ninguna para bloquear los días completos.",
            ),
            (
                {"end_time": "10:00"},
                "start_time",
                "Envía la hora de inicio y la de fin, o ninguna para bloquear los días completos.",
            ),
            ({"start_date": "10/10/2026"}, "start_date", None),
            ({"confirm": "quizás"}, "confirm", "`confirm` debe ser true o false."),
        ],
    )
    def test_invalid_data_is_400(self, staff_client, space, extra, field, message):
        response = staff_client.post(URL, payload(space, **extra), format="json")

        assert response.status_code == 400
        if message:
            assert response.json()[field] == [message]
        else:
            assert field in response.json()
        assert not SpaceBlock.objects.exists()

    def test_missing_reason_is_400(self, staff_client, space):
        body = payload(space)
        del body["reason"]

        response = staff_client.post(URL, body, format="json")

        assert response.status_code == 400
        assert response.json()["reason"] == ["El motivo del bloqueo es obligatorio."]

    @pytest.mark.parametrize("status", [SpaceStatus.MAINTENANCE, SpaceStatus.INACTIVE])
    def test_inactive_space_is_400(self, staff_client, space, status):
        space.status = status
        space.save()

        response = staff_client.post(URL, payload(space), format="json")

        assert response.status_code == 400
        assert response.json()["space"] == ["El espacio no existe o no está activo."]


# --- No affected reservations (CA3) ----------------------------------------------------


class TestWithoutAffectedReservations:
    def test_creates_the_block_directly(self, staff_client, staff, space):
        response = staff_client.post(
            URL,
            payload(space, end_date=NEXT_DAY.isoformat(), start_time="14:00", end_time="16:00"),
            format="json",
        )

        assert response.status_code == 201
        body = response.json()
        assert body["space"] == {"id": space.pk, "name": "Sala de Juntas", "capacity": 10}
        assert (body["start_date"], body["end_date"]) == (DAY.isoformat(), NEXT_DAY.isoformat())
        assert (body["start_time"], body["end_time"]) == ("14:00:00", "16:00:00")
        assert body["reason"] == "Mantenimiento del aire acondicionado"
        assert body["created_by"] == "staff@unicesar.edu.co"
        assert body["cancelled_reservations"] == []
        block = SpaceBlock.objects.get(pk=body["id"])
        assert block.created_by == staff
        assert block.updated_by == staff
        assert not Notification.objects.exists()

    def test_full_day_block_has_no_hours(self, staff_client, space):
        response = staff_client.post(URL, payload(space), format="json")

        assert response.status_code == 201
        block = SpaceBlock.objects.get()
        assert block.start_time is None and block.end_time is None


# --- Preview without confirm (CA1) -----------------------------------------------------


class TestPreview:
    def test_409_lists_affected_and_changes_nothing(self, staff_client, student, space):
        luis = make_user("luis@unicesar.edu.co", "2002", first_name="Luis", last_name="Gómez")
        later = make_reservation(space, luis, start="14:00", end="15:00")
        earlier = make_reservation(space, student, start="08:00", end="09:00")

        response = staff_client.post(URL, payload(space), format="json")

        assert response.status_code == 409
        body = response.json()
        assert body["confirm_required"] is True
        assert body["detail"] == (
            "El bloqueo afecta 2 reserva(s). Envía confirm=true para aplicarlo y cancelarlas."
        )
        assert [r["id"] for r in body["affected_reservations"]] == [earlier.pk, later.pk]
        first = body["affected_reservations"][0]
        assert first["requester_email"] == "ana@unicesar.edu.co"
        assert first["requester"] == "Ana Pérez"
        assert first["status"] == RequestStatus.APPROVED
        assert not SpaceBlock.objects.exists()
        assert status_of(earlier) == status_of(later) == RequestStatus.APPROVED
        assert not ServiceRequestHistory.objects.exists()
        assert not Notification.objects.exists()

    def test_explicit_confirm_false_also_previews(self, staff_client, student, space):
        make_reservation(space, student)

        response = staff_client.post(URL, payload(space, confirm=False), format="json")

        assert response.status_code == 409


# --- Confirm (CA2) ---------------------------------------------------------------------


class TestConfirm:
    def test_creates_block_and_cancels_affected(self, staff_client, staff, student, space):
        luis = make_user("luis@unicesar.edu.co", "2002", first_name="Luis")
        pending = make_reservation(space, student, status=RequestStatus.PENDING)
        approved = make_reservation(space, luis, day=NEXT_DAY, start="14:00", end="16:00")

        response = staff_client.post(
            URL, payload(space, end_date=NEXT_DAY.isoformat(), confirm=True), format="json"
        )

        assert response.status_code == 201
        body = response.json()
        assert [r["id"] for r in body["cancelled_reservations"]] == [pending.pk, approved.pk]
        assert {r["status"] for r in body["cancelled_reservations"]} == {RequestStatus.CANCELLED}
        assert SpaceBlock.objects.get().created_by == staff

        for reservation, previous, requester in (
            (pending, RequestStatus.PENDING, student),
            (approved, RequestStatus.APPROVED, luis),
        ):
            service_request = ServiceRequest.objects.get(pk=reservation.service_request_id)
            assert service_request.status == RequestStatus.CANCELLED
            assert service_request.closed_at is not None
            history = ServiceRequestHistory.objects.get(request=service_request)
            assert history.previous_status == previous
            assert history.new_status == RequestStatus.CANCELLED
            assert history.changed_by == staff
            assert history.reason == "Bloqueo institucional: Mantenimiento del aire acondicionado"
            notification = Notification.objects.get(
                service_request=service_request, event_type=EventType.REQUEST_CANCELLED
            )
            assert notification.user == requester

    def test_confirm_without_affected_is_201(self, staff_client, space):
        response = staff_client.post(URL, payload(space, confirm=True), format="json")

        assert response.status_code == 201
        assert response.json()["cancelled_reservations"] == []


# --- Which reservations are affected ---------------------------------------------------


class TestAffectedReservations:
    def test_full_day_takes_every_active_reservation_of_the_range(self, student, space):
        inside = make_reservation(space, student, start="07:00", end="08:00")
        late = make_reservation(space, student, start="17:00", end="18:00")
        other_day = make_reservation(space, student, day=NEXT_DAY)
        other_space = make_reservation(Space.objects.create(name="Hemeroteca", capacity=5), student)

        found = list(affected_reservations(space, DAY, DAY))

        assert found == [inside, late]
        assert other_day not in found and other_space not in found

    @pytest.mark.parametrize(
        ("start", "end", "affected"),
        [
            ("08:00", "09:30", True),  # overlaps the start
            ("10:30", "12:00", True),  # overlaps the end
            ("09:30", "10:30", True),  # inside the block
            ("08:00", "12:00", True),  # covers the block
            ("08:00", "09:00", False),  # ends when the block starts
            ("11:00", "12:00", False),  # starts when the block ends
        ],
    )
    def test_hours_take_only_overlapping_reservations(self, student, space, start, end, affected):
        reservation = make_reservation(space, student, start=start, end=end)

        found = list(affected_reservations(space, DAY, DAY, time("09:00"), time("11:00")))

        assert (reservation in found) is affected

    def test_hours_apply_on_every_day_of_the_range(self, staff_client, student, space):
        first = make_reservation(space, student, start="09:00", end="10:00")
        second = make_reservation(space, student, day=NEXT_DAY, start="10:00", end="11:00")
        afternoon = make_reservation(space, student, day=NEXT_DAY, start="15:00", end="16:00")

        response = staff_client.post(
            URL,
            payload(
                space,
                end_date=NEXT_DAY.isoformat(),
                start_time="09:00",
                end_time="12:00",
                confirm=True,
            ),
            format="json",
        )

        assert response.status_code == 201
        assert [r["id"] for r in response.json()["cancelled_reservations"]] == [
            first.pk,
            second.pk,
        ]
        assert status_of(afternoon) == RequestStatus.APPROVED

    @pytest.mark.parametrize(
        "status",
        [
            RequestStatus.REJECTED,
            RequestStatus.CANCELLED,
            RequestStatus.COMPLETED,
            RequestStatus.RESCHEDULE_PROPOSED,
        ],
    )
    def test_inactive_statuses_are_not_touched(self, staff_client, student, space, status):
        reservation = make_reservation(space, student, status=status)

        response = staff_client.post(URL, payload(space), format="json")

        assert response.status_code == 201
        assert response.json()["cancelled_reservations"] == []
        assert status_of(reservation) == status
        assert not ServiceRequestHistory.objects.exists()


# --- Service ---------------------------------------------------------------------------


class TestCreateSpaceBlockService:
    def test_looks_up_affected_again_on_confirm(self, staff, student, space):
        """A reservation made after the 409 preview is cancelled too."""
        assert not affected_reservations(space, DAY, DAY).exists()
        late_arrival = make_reservation(space, student)

        block, cancelled = create_space_block(space, DAY, DAY, None, None, " Evento ", staff)

        assert block.reason == "Evento"
        assert cancelled == [late_arrival]
        assert status_of(late_arrival) == RequestStatus.CANCELLED

    def test_reservation_closed_meanwhile_is_skipped(self, staff, student, space, monkeypatch):
        """If cancel_reservation() finds it already closed, the block is still created."""
        reservation = make_reservation(space, student)
        other = make_reservation(space, student, start="14:00", end="15:00")
        original = affected_reservations

        def stale_lookup(*args):
            rows = list(original(*args))
            # Someone cancels the first one between the lookup and the lock.
            ServiceRequest.objects.filter(pk=reservation.service_request_id).update(
                status=RequestStatus.CANCELLED
            )
            return rows

        monkeypatch.setattr("apps.spaces.services.affected_reservations", stale_lookup)

        block, cancelled = create_space_block(space, DAY, DAY, None, None, "Evento", staff)

        assert SpaceBlock.objects.filter(pk=block.pk).exists()
        assert cancelled == [other]
        assert not ServiceRequestHistory.objects.filter(
            request=reservation.service_request_id
        ).exists()

    def test_affected_lookup_does_not_grow_with_rows(
        self, student, space, django_assert_num_queries
    ):
        for hour in range(7, 17):
            make_reservation(space, student, start=f"{hour:02d}:00", end=f"{hour:02d}:30")

        with django_assert_num_queries(1):
            reservations = list(affected_reservations(space, DAY, DAY))
            names = [r.service_request.requester.get_full_name() for r in reservations]

        assert len(names) == 10


# --- List and cancel (HU-20) -----------------------------------------------------------


def make_block(space, start=DAY, end=DAY, **extra):
    return SpaceBlock.objects.create(
        space=space, start_date=start, end_date=end, reason="Mantenimiento", **extra
    )


def cancel_url(block):
    return reverse("spaces:block-cancel", args=[block.pk])


class TestListBlocks:
    def test_lists_blocks_in_force_with_filters(self, staff_client, space):
        other = Space.objects.create(name="Cubículo 1", capacity=2)
        in_range = make_block(space)
        make_block(other)
        make_block(
            space,
            start=NEXT_DAY + datetime.timedelta(days=5),
            end=NEXT_DAY + datetime.timedelta(days=6),
        )
        make_block(space, cancelled_at=timezone.now())

        response = staff_client.get(
            URL, {"space": space.pk, "date_from": DAY.isoformat(), "date_to": NEXT_DAY.isoformat()}
        )

        assert response.status_code == 200
        assert [block["id"] for block in response.json()["results"]] == [in_range.pk]

    def test_a_range_that_only_touches_the_block_finds_it(self, staff_client, space):
        block = make_block(space, start=DAY, end=NEXT_DAY)

        response = staff_client.get(URL, {"date_from": NEXT_DAY.isoformat()})

        assert [b["id"] for b in response.json()["results"]] == [block.pk]

    def test_invalid_filter_is_400(self, staff_client):
        response = staff_client.get(
            URL, {"date_from": NEXT_DAY.isoformat(), "date_to": DAY.isoformat()}
        )

        assert response.status_code == 400
        assert "date_to" in response.json()

    def test_user_without_permission_gets_403(self, student):
        assert client_for(student).get(URL).status_code == 403


class TestCancelBlock:
    def test_cancel_keeps_the_block_and_frees_the_time(self, staff_client, staff, space):
        block = make_block(space, start_time=time("09:00"), end_time=time("11:00"))
        start = datetime.datetime.combine(DAY, time("09:00"))
        end = datetime.datetime.combine(DAY, time("10:00"))
        assert find_conflicts(space, start, end)["blocks"] == [block]

        response = staff_client.post(cancel_url(block), {"reason": "Se movió el evento"})

        assert response.status_code == 200
        body = response.json()
        assert body["cancel_reason"] == "Se movió el evento"
        assert body["cancelled_by"] == staff.email
        assert body["cancelled_at"] is not None
        assert SpaceBlock.objects.filter(pk=block.pk).exists()
        assert find_conflicts(space, start, end)["blocks"] == []
        assert staff_client.get(URL).json()["count"] == 0

    @pytest.mark.parametrize("reason", ["", "   "])
    def test_reason_is_required(self, staff_client, space, reason):
        block = make_block(space)

        response = staff_client.post(cancel_url(block), {"reason": reason})

        assert response.status_code == 400
        assert response.json()["reason"] == ["El motivo de la cancelación es obligatorio."]
        block.refresh_from_db()
        assert block.cancelled_at is None

    def test_already_cancelled_is_400(self, staff_client, space):
        block = make_block(space, cancelled_at=timezone.now(), cancel_reason="Antes")

        response = staff_client.post(cancel_url(block), {"reason": "Otra vez"})

        assert response.status_code == 400
        assert response.json()["detail"] == ["El bloqueo ya estaba cancelado."]

    def test_block_that_already_ended_is_400(self, staff_client, space):
        yesterday = timezone.localdate() - datetime.timedelta(days=1)
        block = make_block(space, start=yesterday, end=yesterday)

        response = staff_client.post(cancel_url(block), {"reason": "Tarde"})

        assert response.status_code == 400
        assert response.json()["detail"] == ["El bloqueo ya terminó: no se puede cancelar."]

    def test_unknown_block_is_404(self, staff_client):
        assert (
            staff_client.post("/api/v1/spaces/blocks/999999/cancel/", {"reason": "x"}).status_code
            == 404
        )

    def test_user_without_permission_gets_403(self, student, space):
        block = make_block(space)

        assert client_for(student).post(cancel_url(block), {"reason": "x"}).status_code == 403
