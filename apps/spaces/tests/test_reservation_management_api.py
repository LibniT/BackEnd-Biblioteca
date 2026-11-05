"""HU-19 · Gestión interna de reservas de espacios (bandeja, decisiones y cambios)."""

import datetime

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import (
    DayOfWeek,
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
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceSchedule, SpaceStatus
from apps.spaces.services import create_space_reservation
from apps.spaces.views import MANAGE_RESERVATIONS
from apps.system_config.models import Holiday

pytestmark = pytest.mark.django_db

LIST_URL = reverse("spaces:manage-reservation-list")
NINE, ELEVEN = datetime.time(9, 0), datetime.time(11, 0)


def detail_url(reservation):
    return reverse("spaces:manage-reservation-detail", kwargs={"pk": reservation.pk})


def action_url(reservation, action):
    return reverse(f"spaces:manage-reservation-{action}", kwargs={"pk": reservation.pk})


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
def day():
    """A future Wednesday that is not a holiday, so the library and the space are open."""
    candidate = datetime.date.today() + datetime.timedelta(days=14)
    while (
        candidate.weekday() != DayOfWeek.WEDNESDAY
        or Holiday.objects.filter(date=candidate).exists()
    ):
        candidate += datetime.timedelta(days=1)
    return candidate


@pytest.fixture
def staff():
    user = make_user(
        "staff@unicesar.edu.co",
        "9002",
        first_name="Personal",
        last_name="Espacios",
        user_type=UserType.ADMINISTRATIVE,
    )
    # "Personal de espacios" gets spaces.manage_reservations from migration spaces.0002.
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
    space = Space.objects.create(name="Sala de Juntas", capacity=10)
    SpaceSchedule.objects.create(
        space=space,
        day_of_week=DayOfWeek.WEDNESDAY,
        start_time=datetime.time(7, 0),
        end_time=datetime.time(18, 0),
    )
    return space


@pytest.fixture
def other_space():
    space = Space.objects.create(name="Hemeroteca", capacity=30)
    SpaceSchedule.objects.create(
        space=space,
        day_of_week=DayOfWeek.WEDNESDAY,
        start_time=datetime.time(7, 0),
        end_time=datetime.time(18, 0),
    )
    return space


def make_reservation(
    space, requester, day, status=RequestStatus.PENDING, start=NINE, end=ELEVEN, attendees=5
):
    service_request = ServiceRequest.objects.create(
        requester=requester, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=day,
        start_time=start,
        end_time=end,
        purpose="Reunión de semillero",
        estimated_attendees=attendees,
    )


def request_of(reservation):
    return ServiceRequest.objects.get(pk=reservation.service_request_id)


def last_history(reservation):
    return ServiceRequestHistory.objects.filter(request=reservation.service_request_id).last()


def notified(reservation, event):
    return Notification.objects.filter(
        service_request=reservation.service_request_id, event_type=event
    )


# --- Permissions -----------------------------------------------------------------------


class TestPermissions:
    def test_anonymous_gets_401(self, api_client):
        assert api_client.get(LIST_URL).status_code == 401

    def test_user_without_permission_gets_403(self, student, space, day):
        reservation = make_reservation(space, student, day)
        client = client_for(student)

        assert client.get(LIST_URL).status_code == 403
        assert client.get(detail_url(reservation)).status_code == 403
        assert client.patch(detail_url(reservation), {"purpose": "x"}).status_code == 403
        for action in ("approve", "reject", "cancel"):
            assert client.post(action_url(reservation, action), {"reason": "x"}).status_code == 403
        assert request_of(reservation).status == RequestStatus.PENDING

    def test_staff_with_permission_gets_200(self, staff, staff_client):
        assert staff.has_perm(MANAGE_RESERVATIONS)
        assert staff_client.get(LIST_URL).status_code == 200


# --- Inbox -----------------------------------------------------------------------------


class TestInbox:
    def test_lists_only_space_reservations_newest_first(self, staff_client, student, space, day):
        first = make_reservation(space, student, day)
        second = make_reservation(
            space, student, day, start=datetime.time(14, 0), end=datetime.time(15, 0)
        )
        ServiceRequest.objects.create(requester=student, request_type=RequestType.TRAINING)

        body = staff_client.get(LIST_URL).json()

        assert body["count"] == 2
        assert [r["id"] for r in body["results"]] == [second.pk, first.pk]
        item = body["results"][0]
        assert item["status"] == RequestStatus.PENDING
        assert item["status_display"] == "Pendiente"
        assert item["space"] == {"id": space.pk, "name": "Sala de Juntas", "capacity": 10}
        assert item["requester"]["email"] == "ana@unicesar.edu.co"
        assert item["requester"]["institutional_id"] == "1001"
        assert item["requester"]["full_name"] == "Ana Pérez"

    def test_filters(self, staff_client, student, space, other_space, day):
        luis = make_user("luis@unicesar.edu.co", "2002", first_name="Luis", last_name="Gómez")
        pending = make_reservation(space, student, day)
        approved = make_reservation(
            other_space, luis, day + datetime.timedelta(days=7), RequestStatus.APPROVED
        )

        def ids(**params):
            return [r["id"] for r in staff_client.get(LIST_URL, params).json()["results"]]

        assert ids(status="APPROVED") == [approved.pk]
        assert ids(space=space.pk) == [pending.pk]
        assert ids(date_from=(day + datetime.timedelta(days=1)).isoformat()) == [approved.pk]
        assert ids(date_to=day.isoformat()) == [pending.pk]
        assert ids(search="gómez") == [approved.pk]
        assert ids(search="1001") == [pending.pk]
        assert ids(search="ANA@UNICESAR") == [pending.pk]

    @pytest.mark.parametrize(
        ("params", "field"),
        [
            ({"status": "ARCHIVED"}, "status"),
            ({"space": "abc"}, "space"),
            ({"date_from": "21/10/2026"}, "date_from"),
            ({"date_from": "2026-10-20", "date_to": "2026-10-10"}, "date_to"),
        ],
    )
    def test_invalid_filters_are_400(self, staff_client, params, field):
        response = staff_client.get(LIST_URL, params)

        assert response.status_code == 400
        assert field in response.json()

    def test_invalid_status_message_in_spanish(self, staff_client):
        response = staff_client.get(LIST_URL, {"status": "ARCHIVED"})
        assert response.json()["status"][0].startswith("Estado no válido")

    def test_is_paginated(self, staff_client, student, space, day):
        for week in range(21):
            make_reservation(space, student, day + datetime.timedelta(days=7 * week))

        body = staff_client.get(LIST_URL).json()

        assert body["count"] == 21
        assert len(body["results"]) == 20
        assert body["next"] is not None


# --- Detail ----------------------------------------------------------------------------


class TestDetail:
    def test_includes_requester_and_history(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day)
        ServiceRequestHistory.objects.create(
            request=reservation.service_request,
            previous_status="",
            new_status=RequestStatus.PENDING,
            changed_by=student,
            reason="Solicitud creada por el usuario.",
        )

        response = staff_client.get(detail_url(reservation))

        assert response.status_code == 200
        body = response.json()
        assert body["requester"]["email"] == "ana@unicesar.edu.co"
        assert body["created_by"] is None
        assert body["history"] == [
            {
                "previous_status": "",
                "previous_status_display": "",
                "new_status": RequestStatus.PENDING,
                "new_status_display": "Pendiente",
                "changed_by": "ana@unicesar.edu.co",
                "changed_by_name": "Ana Pérez",
                "reason": "Solicitud creada por el usuario.",
                "created_at": body["history"][0]["created_at"],
            }
        ]

    def test_other_request_types_are_404(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day)
        ServiceRequest.objects.filter(pk=reservation.service_request_id).update(
            request_type=RequestType.TRAINING
        )
        assert staff_client.get(detail_url(reservation)).status_code == 404

    def test_put_is_not_allowed(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day)
        assert staff_client.put(detail_url(reservation), {}, format="json").status_code == 405


# --- Approve ---------------------------------------------------------------------------


class TestApprove:
    @pytest.mark.parametrize("status", [RequestStatus.PENDING, RequestStatus.RESCHEDULE_PROPOSED])
    def test_approves_with_history_and_notification(
        self, staff_client, staff, student, space, day, status
    ):
        reservation = make_reservation(space, student, day, status)

        response = staff_client.post(action_url(reservation, "approve"), {}, format="json")

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.APPROVED
        assert request_of(reservation).status == RequestStatus.APPROVED
        assert request_of(reservation).closed_at is None
        history = last_history(reservation)
        assert (history.previous_status, history.new_status) == (status, RequestStatus.APPROVED)
        assert history.changed_by == staff
        assert history.reason == ""
        assert notified(reservation, EventType.REQUEST_APPROVED).get().user == student

    def test_optional_reason_is_saved(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day)

        staff_client.post(
            action_url(reservation, "approve"), {"reason": "Todo en orden."}, format="json"
        )

        assert last_history(reservation).reason == "Todo en orden."

    def test_already_approved(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day, RequestStatus.APPROVED)

        response = staff_client.post(action_url(reservation, "approve"), {}, format="json")

        assert response.status_code == 400
        assert response.json()["detail"] == ["La reserva ya está aprobada."]

    @pytest.mark.parametrize(
        "status", [RequestStatus.REJECTED, RequestStatus.CANCELLED, RequestStatus.COMPLETED]
    )
    def test_invalid_status_is_400(self, staff_client, student, space, day, status):
        reservation = make_reservation(space, student, day, status)

        response = staff_client.post(action_url(reservation, "approve"), {}, format="json")

        assert response.status_code == 400
        assert request_of(reservation).status == status
        assert not notified(reservation, EventType.REQUEST_APPROVED).exists()

    def test_conflict_with_a_later_block_is_409(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day)
        SpaceBlock.objects.create(
            space=space,
            start_date=day,
            end_date=day,
            start_time=datetime.time(10, 0),
            end_time=datetime.time(12, 0),
            reason="Mantenimiento",
        )

        response = staff_client.post(action_url(reservation, "approve"), {}, format="json")

        assert response.status_code == 409
        assert response.json()["error_code"] == "SCHEDULE_CONFLICT"
        assert request_of(reservation).status == RequestStatus.PENDING


# --- Reject ----------------------------------------------------------------------------


class TestReject:
    def test_rejects_with_reason(self, staff_client, staff, student, space, day):
        reservation = make_reservation(space, student, day)

        response = staff_client.post(
            action_url(reservation, "reject"),
            {"reason": "El espacio se usará para un evento institucional."},
            format="json",
        )

        assert response.status_code == 200
        service_request = request_of(reservation)
        assert service_request.status == RequestStatus.REJECTED
        assert service_request.closed_at is not None
        history = last_history(reservation)
        assert history.new_status == RequestStatus.REJECTED
        assert history.changed_by == staff
        assert history.reason == "El espacio se usará para un evento institucional."
        assert notified(reservation, EventType.REQUEST_REJECTED).exists()
        assert response.json()["history"][-1]["reason"] == history.reason

    @pytest.mark.parametrize("body", [{}, {"reason": ""}, {"reason": "   "}])
    def test_reason_is_required(self, staff_client, student, space, day, body):
        reservation = make_reservation(space, student, day)

        response = staff_client.post(action_url(reservation, "reject"), body, format="json")

        assert response.status_code == 400
        assert response.json() == {"reason": ["El motivo del rechazo es obligatorio."]}
        assert request_of(reservation).status == RequestStatus.PENDING
        assert last_history(reservation) is None

    @pytest.mark.parametrize(
        ("status", "message"),
        [
            (RequestStatus.REJECTED, "La reserva ya está rechazada."),
            (RequestStatus.APPROVED, "Solo se pueden rechazar reservas pendientes."),
        ],
    )
    def test_invalid_status_is_400(self, staff_client, student, space, day, status, message):
        reservation = make_reservation(space, student, day, status)

        response = staff_client.post(
            action_url(reservation, "reject"), {"reason": "Motivo"}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["detail"] == [message]


# --- Cancel ----------------------------------------------------------------------------


class TestCancel:
    def test_cancels_through_cancel_reservation(self, staff_client, staff, student, space, day):
        reservation = make_reservation(space, student, day, RequestStatus.APPROVED)

        response = staff_client.post(
            action_url(reservation, "cancel"), {"reason": "Cierre de la sala."}, format="json"
        )

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.CANCELLED
        assert request_of(reservation).closed_at is not None
        history = last_history(reservation)
        assert history.previous_status == RequestStatus.APPROVED
        assert history.changed_by == staff
        assert notified(reservation, EventType.REQUEST_CANCELLED).exists()

    def test_reason_is_required(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day, RequestStatus.APPROVED)

        response = staff_client.post(action_url(reservation, "cancel"), {}, format="json")

        assert response.status_code == 400
        assert response.json() == {"reason": ["El motivo de la cancelación es obligatorio."]}
        assert request_of(reservation).status == RequestStatus.APPROVED

    def test_already_cancelled(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day, RequestStatus.CANCELLED)

        response = staff_client.post(
            action_url(reservation, "cancel"), {"reason": "Motivo"}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["detail"] == ["La reserva ya está cancelada."]

    def test_missing_reservation_is_404(self, staff_client):
        url = reverse("spaces:manage-reservation-cancel", kwargs={"pk": 999999})
        assert staff_client.post(url, {"reason": "x"}, format="json").status_code == 404


# --- Modify ----------------------------------------------------------------------------


class TestModify:
    def test_changes_are_saved_with_history_and_notification(
        self, staff_client, staff, student, space, day
    ):
        reservation = make_reservation(space, student, day, RequestStatus.APPROVED)

        response = staff_client.patch(
            detail_url(reservation),
            {
                "start_time": "10:00",
                "end_time": "12:00",
                "estimated_attendees": 8,
                "reason": "Pedido por el solicitante.",
            },
            format="json",
        )

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.APPROVED
        reservation.refresh_from_db()
        assert (reservation.start_time, reservation.end_time) == (
            datetime.time(10, 0),
            datetime.time(12, 0),
        )
        assert reservation.estimated_attendees == 8
        history = last_history(reservation)
        assert history.previous_status == history.new_status == RequestStatus.APPROVED
        assert history.changed_by == staff
        assert history.reason == (
            "Reserva modificada: horario 09:00-11:00 → 10:00-12:00; asistentes 5 → 8. "
            "Motivo: Pedido por el solicitante."
        )
        assert notified(reservation, EventType.REQUEST_MODIFIED).get().user == student

    def test_does_not_conflict_with_itself(self, staff_client, student, space, day):
        """Moving inside its own time works because exclude_id skips the reservation."""
        reservation = make_reservation(space, student, day)

        response = staff_client.patch(detail_url(reservation), {"end_time": "10:30"}, format="json")

        assert response.status_code == 200
        assert request_of(reservation).status == RequestStatus.PENDING

    def test_change_space_and_date(self, staff_client, student, space, other_space, day):
        reservation = make_reservation(space, student, day)
        new_day = day + datetime.timedelta(days=7)

        response = staff_client.patch(
            detail_url(reservation),
            {"space": other_space.pk, "date": new_day.isoformat()},
            format="json",
        )

        assert response.status_code == 200
        assert response.json()["space"]["name"] == "Hemeroteca"
        reservation.refresh_from_db()
        assert (reservation.space, reservation.date) == (other_space, new_day)

    def test_conflict_is_409_with_alternatives(self, staff_client, student, space, day):
        make_reservation(space, student, day, RequestStatus.APPROVED)
        reservation = make_reservation(
            space, student, day, start=datetime.time(14, 0), end=datetime.time(15, 0)
        )

        response = staff_client.patch(
            detail_url(reservation), {"start_time": "10:00", "end_time": "11:00"}, format="json"
        )

        assert response.status_code == 409
        body = response.json()
        assert body["error_code"] == "SCHEDULE_CONFLICT"
        assert body["alternative_slots"]
        reservation.refresh_from_db()
        assert reservation.start_time == datetime.time(14, 0)
        assert last_history(reservation) is None

    def test_capacity_exceeded_is_400(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day)

        response = staff_client.patch(
            detail_url(reservation), {"estimated_attendees": 11}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["error_code"] == "CAPACITY_EXCEEDED"
        reservation.refresh_from_db()
        assert reservation.estimated_attendees == 5

    @pytest.mark.parametrize(
        ("status", "message"),
        [
            (RequestStatus.REJECTED, "No se puede modificar una reserva rechazada."),
            (RequestStatus.CANCELLED, "No se puede modificar una reserva cancelada."),
            (RequestStatus.COMPLETED, "No se puede modificar una reserva finalizada."),
        ],
    )
    def test_closed_status_is_400(self, staff_client, student, space, day, status, message):
        reservation = make_reservation(space, student, day, status)

        response = staff_client.patch(detail_url(reservation), {"purpose": "x"}, format="json")

        assert response.status_code == 400
        assert response.json()["detail"] == [message]

    @pytest.mark.parametrize(
        ("body", "field"),
        [
            ({}, "detail"),
            ({"reason": "solo motivo"}, "detail"),
            ({"end_time": "08:00"}, "end_time"),
            ({"estimated_attendees": 0}, "estimated_attendees"),
            ({"purpose": ""}, "purpose"),
            ({"date": "mañana"}, "date"),
        ],
    )
    def test_invalid_body_is_400(self, staff_client, student, space, day, body, field):
        reservation = make_reservation(space, student, day)

        response = staff_client.patch(detail_url(reservation), body, format="json")

        assert response.status_code == 400
        assert field in response.json()

    def test_inactive_space_is_rejected(self, staff_client, student, space, other_space, day):
        other_space.status = SpaceStatus.MAINTENANCE
        other_space.save()
        reservation = make_reservation(space, student, day)

        response = staff_client.patch(
            detail_url(reservation), {"space": other_space.pk}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["space"] == ["El espacio no existe o no está activo."]

    def test_same_values_are_no_changes(self, staff_client, student, space, day):
        reservation = make_reservation(space, student, day)

        response = staff_client.patch(
            detail_url(reservation), {"start_time": "09:00"}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["detail"] == ["No hay cambios para guardar."]


# --- Create for a third party ----------------------------------------------------------


class TestCreateForThirdParty:
    @pytest.fixture
    def payload(self, space, day):
        return {
            "requester_email": "ANA@unicesar.edu.co",
            "space": space.pk,
            "date": day.isoformat(),
            "start_time": "09:00",
            "end_time": "11:00",
            "purpose": "Reunión del semillero",
            "estimated_attendees": 6,
        }

    def test_creates_pending_for_the_requester(self, staff_client, staff, student, payload):
        response = staff_client.post(LIST_URL, payload, format="json")

        assert response.status_code == 201
        body = response.json()
        assert body["status"] == RequestStatus.PENDING
        assert body["requester"]["email"] == "ana@unicesar.edu.co"
        assert body["created_by"] == "staff@unicesar.edu.co"
        reservation = SpaceReservation.objects.get(pk=body["id"])
        service_request = reservation.service_request
        assert service_request.requester == student
        assert service_request.created_by == staff
        history = last_history(reservation)
        assert history.new_status == RequestStatus.PENDING
        assert history.changed_by == staff
        assert history.reason == "Solicitud creada por el personal en nombre del usuario."
        assert notified(reservation, EventType.REQUEST_CREATED).get().user == student

    def test_space_without_approval_is_approved_at_once(
        self, staff_client, staff, student, space, payload
    ):
        space.requires_approval = False
        space.save()

        response = staff_client.post(LIST_URL, payload, format="json")

        assert response.status_code == 201
        assert response.json()["status"] == RequestStatus.APPROVED
        reservation = SpaceReservation.objects.get(pk=response.json()["id"])
        history = last_history(reservation)
        assert history.new_status == RequestStatus.APPROVED
        assert history.changed_by == staff
        assert history.reason == (
            "Solicitud creada por el personal en nombre del usuario. "
            "Aprobada automáticamente: el espacio no requiere aprobación."
        )
        assert notified(reservation, EventType.REQUEST_APPROVED).get().user == student
        assert not notified(reservation, EventType.REQUEST_CREATED).exists()

    def test_unknown_email_is_400(self, staff_client, payload):
        payload["requester_email"] = "nadie@unicesar.edu.co"

        response = staff_client.post(LIST_URL, payload, format="json")

        assert response.status_code == 400
        assert response.json()["requester_email"] == ["No existe un usuario activo con ese correo."]
        assert not SpaceReservation.objects.exists()

    def test_conflict_is_409(self, staff_client, student, space, day, payload):
        make_reservation(space, student, day, RequestStatus.APPROVED, start=datetime.time(10, 0))

        response = staff_client.post(LIST_URL, payload, format="json")

        assert response.status_code == 409
        assert response.json()["error_code"] == "SCHEDULE_CONFLICT"
        assert "alternative_slots" in response.json()
        assert SpaceReservation.objects.count() == 1

    def test_capacity_exceeded_is_400(self, staff_client, student, payload):
        payload["estimated_attendees"] = 11

        response = staff_client.post(LIST_URL, payload, format="json")

        assert response.status_code == 400
        assert response.json()["error_code"] == "CAPACITY_EXCEEDED"

    def test_missing_fields_are_400_in_spanish(self, staff_client):
        response = staff_client.post(LIST_URL, {}, format="json")

        assert response.status_code == 400
        errors = response.json()
        assert errors["requester_email"] == ["El correo del solicitante es obligatorio."]
        assert errors["space"] == ["El espacio es obligatorio."]
        assert errors["date"] == ["La fecha es obligatoria."]
        assert errors["purpose"] == ["El propósito de la reserva es obligatorio."]

    def test_end_before_start_is_400(self, staff_client, student, payload):
        payload["end_time"] = "08:00"

        response = staff_client.post(LIST_URL, payload, format="json")

        assert response.status_code == 400
        assert response.json()["end_time"] == [
            "La hora de fin debe ser posterior a la hora de inicio."
        ]


def test_user_reservation_without_created_by_keeps_hu18_behaviour(student, space, day):
    """create_space_reservation() without created_by works as in HU-18."""
    result = create_space_reservation(student, space, day, NINE, ELEVEN, 3, purpose="Estudio")

    service_request = result["service_request"]
    assert service_request.created_by is None
    history = ServiceRequestHistory.objects.get(request=service_request)
    assert history.changed_by == student
    assert history.reason == "Solicitud creada por el usuario."


class TestQueries:
    def test_inbox_and_detail_do_not_grow_with_rows(self, staff_client, student, space, day):
        """select_related / prefetch_related avoid one query per reservation or history."""

        def count(url):
            with CaptureQueriesContext(connection) as ctx:
                assert staff_client.get(url).status_code == 200
            return len(ctx)

        reservation = make_reservation(space, student, day)
        count(LIST_URL)  # warm-up: the first request also loads the user's permissions
        inbox_one, detail_one = count(LIST_URL), count(detail_url(reservation))

        for week in range(1, 6):
            luis = make_user(f"u{week}@unicesar.edu.co", f"20{week}")
            make_reservation(space, luis, day + datetime.timedelta(days=7 * week))
        for _ in range(5):
            ServiceRequestHistory.objects.create(
                request=reservation.service_request,
                new_status=RequestStatus.PENDING,
                changed_by=student,
            )

        assert count(LIST_URL) == inbox_one
        assert count(detail_url(reservation)) == detail_one
