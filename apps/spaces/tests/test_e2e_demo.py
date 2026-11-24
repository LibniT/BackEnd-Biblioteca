"""E2E · Flujo completo del módulo de espacios sobre los datos de demo (HU-16 a HU-20, HU-27).

Recorre el guion de docs/GUION_DEMO_E2E.md contra la API con login JWT real:
visitante → docente → personal de espacios → bloqueo → verificación final. Los casos
borde de cada historia viven en sus propias pruebas; aquí solo se comprueba que las
piezas encajan entre sí.
"""

import datetime
from io import StringIO

import pytest
from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import RequestStatus, ServiceRequestHistory
from apps.notifications.models import EventType, Notification, NotificationStatus
from apps.spaces.management.commands.seed_spaces_demo import DEMO_PASSWORD
from apps.spaces.models import Space, SpaceBlock, SpaceReservation
from apps.system_config.business_days import MIN_NOTICE_PARAMETER
from apps.system_config.models import GeneralParameter

pytestmark = pytest.mark.django_db

# A fixed Sunday, so the seeded reservations always land on Mon 11 and Tue 12.
TODAY = datetime.date(2030, 2, 10)
MONDAY = "2030-02-11"


def login(email: str) -> APIClient:
    client = APIClient()
    response = client.post(
        reverse("core:token-obtain-pair"),
        {"email": email, "password": DEMO_PASSWORD},
        format="json",
    )
    assert response.status_code == 200, response.content
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")
    return client


def call(client, method, url, expected, data=None):
    response = getattr(client, method)(url, data, format="json")
    assert response.status_code == expected, response.content
    return response.json() if response.content else None


def reservation_url(name, reservation):
    return reverse(f"spaces:manage-reservation-{name}", kwargs={"pk": reservation.pk})


def slots_of(availability, day):
    found = next(d for d in availability["days"] if d["date"] == day)
    return [(s["start"][:5], s["end"][:5], s["state"]) for s in found["slots"]]


@pytest.fixture
def demo(settings, monkeypatch):
    settings.DEBUG = True  # seed_spaces_demo refuses to run without it
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: TODAY)
    # The demo books for the next day; the 3-day notice is covered in test_reservation_api.
    GeneralParameter.objects.filter(code=MIN_NOTICE_PARAMETER).update(value="0")
    call_command("seed_spaces_demo", stdout=StringIO())
    spaces = {space.name: space for space in Space.objects.all()}
    reservations = SpaceReservation.objects.order_by("date", "start_time")
    by_slot = {(r.space.name, r.date.isoformat(), r.start_time.hour): r for r in reservations}
    return spaces, by_slot


def test_full_spaces_flow(demo, django_capture_on_commit_callbacks):
    spaces, seeded = demo
    biblioteca, sala, hemeroteca = (
        spaces["Biblioteca"],
        spaces["Sala de Juntas"],
        spaces["Hemeroteca"],
    )
    to_approve = seeded[("Biblioteca", MONDAY, 9)]
    to_reject = seeded[("Sala de Juntas", MONDAY, 14)]
    to_cancel = seeded[("Biblioteca", "2030-02-12", 10)]

    with django_capture_on_commit_callbacks(execute=True):
        # --- 1. Visitor: catalog and availability (HU-16 / HU-17) ----------------------
        visitor = APIClient()
        catalog = call(visitor, "get", reverse("spaces:space-list"), 200)
        assert {s["name"] for s in catalog["spaces"]} == {
            "Biblioteca",
            "Sala de Juntas",
            "Hemeroteca",
        }
        week = call(
            visitor,
            "get",
            reverse("spaces:space-availability", kwargs={"pk": biblioteca.pk}),
            200,
            {"view": "week", "date": MONDAY},
        )
        assert ("09:00", "11:00", "reserved") in slots_of(week, MONDAY)
        assert "docente@unicesar.edu.co" not in str(week)  # no personal data (CA3)

        # --- 2. Student: requests a reservation (HU-18) --------------------------------
        student = login("docente@unicesar.edu.co")
        created = call(
            student,
            "post",
            reverse("spaces:reservation-create"),
            201,
            {
                "space": sala.pk,
                "date": MONDAY,
                "start_time": "09:00",
                "end_time": "10:00",
                "purpose": "Ensayo de sustentación",
                "accept_terms": True,
                "estimated_attendees": 6,
            },
        )
        assert created["status"] == RequestStatus.PENDING
        own = SpaceReservation.objects.get(pk=created["id"])
        conflict = call(
            student,
            "post",
            reverse("spaces:reservation-create"),
            409,
            {
                "space": biblioteca.pk,
                "date": MONDAY,
                "start_time": "10:00",
                "end_time": "11:00",
                "purpose": "Choca con la reserva pendiente",
                "accept_terms": True,
                "estimated_attendees": 2,
            },
        )
        assert conflict["alternative_slots"]
        call(student, "get", reverse("spaces:manage-reservation-list"), 403)

        # --- 3. Staff: inbox and decisions (HU-19) -------------------------------------
        staff = login("staff@unicesar.edu.co")
        inbox_url = reverse("spaces:manage-reservation-list")
        assert call(staff, "get", inbox_url, 200)["count"] == 4
        pending = call(staff, "get", inbox_url, 200, {"status": "PENDING"})
        assert {r["id"] for r in pending["results"]} == {to_approve.pk, to_reject.pk, own.pk}
        assert call(staff, "get", inbox_url, 200, {"space": sala.pk})["count"] == 2

        approved = call(staff, "post", reservation_url("approve", to_approve), 200, {})
        assert approved["status"] == RequestStatus.APPROVED
        call(staff, "post", reservation_url("reject", to_reject), 400, {})  # reason missing
        rejected = call(
            staff,
            "post",
            reservation_url("reject", to_reject),
            200,
            {"reason": "La sala estará en mantenimiento."},
        )
        assert rejected["status"] == RequestStatus.REJECTED
        cancelled = call(
            staff,
            "post",
            reservation_url("cancel", to_cancel),
            200,
            {"reason": "El taller se reprogramó."},
        )
        assert cancelled["status"] == RequestStatus.CANCELLED

        for_third = call(
            staff,
            "post",
            inbox_url,
            201,
            {
                "requester_email": "docente@unicesar.edu.co",
                "space": hemeroteca.pk,
                "date": MONDAY,
                "start_time": "08:00",
                "end_time": "10:00",
                "purpose": "Consulta de prensa histórica",
                "estimated_attendees": 5,
            },
        )
        assert for_third["status"] == RequestStatus.PENDING
        assert for_third["created_by"] == "staff@unicesar.edu.co"
        third = SpaceReservation.objects.get(pk=for_third["id"])
        modified = call(
            staff, "patch", reservation_url("detail", third), 200, {"end_time": "11:00"}
        )
        assert modified["end_time"] == "11:00:00"
        assert modified["status"] == RequestStatus.PENDING

        # --- 4. Staff: block with preview and confirmation (HU-20) ---------------------
        block = {
            "space": sala.pk,
            "start_date": MONDAY,
            "end_date": MONDAY,
            "start_time": "08:00",
            "end_time": "12:00",
            "reason": "Visita de acreditación",
        }
        preview = call(staff, "post", reverse("spaces:block-create"), 409, block)
        assert preview["confirm_required"] is True
        assert [r["id"] for r in preview["affected_reservations"]] == [own.pk]
        assert not SpaceBlock.objects.filter(space=sala).exists()

        applied = call(
            staff, "post", reverse("spaces:block-create"), 201, {**block, "confirm": True}
        )
        assert [r["id"] for r in applied["cancelled_reservations"]] == [own.pk]
        public_day = call(
            visitor,
            "get",
            reverse("spaces:space-availability", kwargs={"pk": sala.pk}),
            200,
            {"date": MONDAY},
        )
        assert ("08:00", "12:00", "blocked") in slots_of(public_day, MONDAY)

    # --- 5. Final check: statuses, history and notifications ---------------------------
    expected = {
        to_approve: (RequestStatus.APPROVED, [EventType.REQUEST_APPROVED]),
        to_reject: (RequestStatus.REJECTED, [EventType.REQUEST_REJECTED]),
        to_cancel: (RequestStatus.CANCELLED, [EventType.REQUEST_CANCELLED]),
        own: (
            RequestStatus.CANCELLED,
            [EventType.REQUEST_CREATED, EventType.REQUEST_CANCELLED],
        ),
        third: (RequestStatus.PENDING, [EventType.REQUEST_CREATED, EventType.REQUEST_MODIFIED]),
    }
    for reservation, (status, events) in expected.items():
        reservation.service_request.refresh_from_db()
        assert reservation.service_request.status == status, reservation
        history = ServiceRequestHistory.objects.filter(request=reservation.service_request)
        assert history.last().new_status == status
        notifications = Notification.objects.filter(
            service_request=reservation.service_request
        ).order_by("created_at", "pk")
        assert [n.event_type for n in notifications] == events, reservation

    assert (
        ServiceRequestHistory.objects.get(
            request=own.service_request, new_status=RequestStatus.CANCELLED
        ).reason
        == "Bloqueo institucional: Visita de acreditación"
    )
    # HU-27: every notification went out as an e-mail to the student.
    notifications = Notification.objects.all()
    assert {n.status for n in notifications} == {NotificationStatus.SENT}
    assert len(mail.outbox) == notifications.count() == 7
    assert {m.to[0] for m in mail.outbox} == {"docente@unicesar.edu.co"}
