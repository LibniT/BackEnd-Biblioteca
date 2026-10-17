"""HU-17 · Consultar la disponibilidad de un espacio por semana y por mes."""

import datetime

import pytest
from django.urls import reverse

from apps.core.models import RequestType, ServiceRequest, User, UserType
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceSchedule, SpaceStatus
from apps.system_config.models import Holiday

pytestmark = pytest.mark.django_db

WEDNESDAY = datetime.date(2026, 10, 21)
MONDAY = datetime.date(2026, 10, 19)


def availability_url(pk):
    return reverse("spaces:space-availability", kwargs={"pk": pk})


@pytest.fixture
def sala():
    space = Space.objects.create(name="Sala de Juntas", capacity=12)
    for weekday in range(5):
        SpaceSchedule.objects.create(
            space=space,
            day_of_week=weekday,
            start_time=datetime.time(8),
            end_time=datetime.time(12),
        )
    return space


@pytest.fixture
def requester():
    return User.objects.create_user(
        email="ana@unicesar.edu.co",
        institutional_id="1001",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


def reserve(space, user, day, start, end):
    request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.SPACE_RESERVATION
    )
    return SpaceReservation.objects.create(
        service_request=request,
        space=space,
        date=day,
        start_time=datetime.time(start),
        end_time=datetime.time(end),
        purpose="Sustentación de tesis de Ana",
        estimated_attendees=4,
    )


class TestCA1Views:
    def test_week_runs_monday_to_sunday(self, api_client, sala):
        response = api_client.get(availability_url(sala.pk), {"date": "2026-10-21"})

        assert response.status_code == 200
        body = response.json()
        assert body["view"] == "week"
        assert (body["start"], body["end"]) == ("2026-10-19", "2026-10-25")
        assert [d["date"] for d in body["days"]][0] == "2026-10-19"
        assert len(body["days"]) == 7
        assert body["space"] == {"id": sala.pk, "name": "Sala de Juntas", "capacity": 12}

    def test_month_covers_every_day(self, api_client, sala):
        body = api_client.get(
            availability_url(sala.pk), {"view": "month", "date": "2026-02-10"}
        ).json()

        assert (body["start"], body["end"]) == ("2026-02-01", "2026-02-28")
        assert len(body["days"]) == 28

    def test_defaults_to_this_week(self, api_client, sala, monkeypatch):
        monkeypatch.setattr("django.utils.timezone.localdate", lambda: WEDNESDAY)

        body = api_client.get(availability_url(sala.pk)).json()

        assert body["start"] == "2026-10-19"


class TestCA2States:
    def test_available_reserved_and_blocked(self, api_client, sala, requester):
        reserve(sala, requester, MONDAY, 9, 10)
        SpaceBlock.objects.create(
            space=sala,
            start_date=MONDAY,
            end_date=MONDAY,
            start_time=datetime.time(11),
            end_time=datetime.time(12),
            reason="Visita de acreditación",
        )

        monday = api_client.get(availability_url(sala.pk), {"date": "2026-10-19"}).json()["days"][0]

        assert monday["is_open"] is True
        assert monday["day_of_week"] == 0
        assert [(s["start"], s["end"], s["state"]) for s in monday["slots"]] == [
            ("08:00:00", "09:00:00", "available"),
            ("09:00:00", "10:00:00", "reserved"),
            ("10:00:00", "11:00:00", "available"),
            ("11:00:00", "12:00:00", "blocked"),
        ]

    def test_closed_days_say_why(self, api_client, sala):
        Holiday.objects.create(date=MONDAY, name="Día de la Raza")

        days = api_client.get(availability_url(sala.pk), {"date": "2026-10-19"}).json()["days"]

        assert days[0]["is_open"] is False
        assert days[0]["closed_reason"] == "Festivo: Día de la Raza."
        assert days[0]["slots"] == []
        assert days[5]["closed_reason"] == "La Biblioteca no atiende ese día."


class TestCA3NoPersonalData:
    def test_reservations_show_no_personal_data(self, api_client, sala, requester):
        reserve(sala, requester, MONDAY, 9, 10)

        text = api_client.get(availability_url(sala.pk), {"date": "2026-10-19"}).content.decode()

        for private in ("Ana", "Pérez", "ana@unicesar.edu.co", "Sustentación", "requester"):
            assert private not in text

    def test_slot_carries_only_times_and_state(self, api_client, sala, requester):
        reserve(sala, requester, MONDAY, 9, 10)

        day = api_client.get(availability_url(sala.pk), {"date": "2026-10-19"}).json()["days"][0]

        assert all(set(slot) == {"start", "end", "state"} for slot in day["slots"])


class TestRequest:
    def test_needs_no_session(self, api_client, sala):
        assert api_client.get(availability_url(sala.pk)).status_code == 200

    @pytest.mark.parametrize("status", [SpaceStatus.MAINTENANCE, SpaceStatus.INACTIVE])
    def test_unavailable_space_is_404(self, api_client, sala, status):
        sala.status = status
        sala.save()

        assert api_client.get(availability_url(sala.pk)).status_code == 404

    def test_unknown_space_is_404(self, api_client):
        assert api_client.get(availability_url(999999)).status_code == 404

    @pytest.mark.parametrize(
        ("params", "field", "message"),
        [
            ({"view": "year"}, "view", "Vista no válida. Usa week o month."),
            ({"date": "21/10/2026"}, "date", "La fecha no es válida. Usa el formato AAAA-MM-DD."),
        ],
    )
    def test_invalid_query(self, api_client, sala, params, field, message):
        response = api_client.get(availability_url(sala.pk), params)

        assert response.status_code == 400
        assert response.json()[field] == [message]
