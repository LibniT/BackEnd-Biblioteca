"""HU-15 · Agenda del facilitador."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.advisories.tests.conftest import (
    NEXT_MONDAY,
    client_for,
    make_appointment,
    make_schedule,
    make_slot,
    make_user,
)
from apps.core.models import RequestStatus

pytestmark = pytest.mark.django_db

AGENDA_URL = reverse("advisories:agenda")
YESTERDAY = timezone.localdate() - datetime.timedelta(days=1)


@pytest.fixture
def schedule(topic, facilitator):
    return make_schedule(topic, facilitator, start_date=YESTERDAY)


@pytest.fixture
def appointment(schedule, student):
    slot = make_slot(schedule, NEXT_MONDAY, datetime.time(8), datetime.time(9))
    return make_appointment(slot, student)


@pytest.fixture
def past_appointment(schedule, student):
    slot = make_slot(schedule, YESTERDAY, datetime.time(8), datetime.time(9))
    return make_appointment(slot, student)


class TestCA1Agenda:
    def test_day_and_week_views_show_only_my_appointments(self, facilitator, appointment, topic):
        other = make_user("otro@unicesar.edu.co", "9300")
        other_slot = make_slot(
            make_schedule(topic, other), NEXT_MONDAY, datetime.time(8), datetime.time(9)
        )
        make_appointment(other_slot, make_user("x@unicesar.edu.co", "9301"))
        client = client_for(facilitator)

        day = client.get(AGENDA_URL, {"view": "day", "date": NEXT_MONDAY.isoformat()}).json()
        wednesday = NEXT_MONDAY + datetime.timedelta(days=2)
        week = client.get(AGENDA_URL, {"view": "week", "date": wednesday.isoformat()}).json()

        assert [row["id"] for row in day["appointments"]] == [appointment.pk]
        assert (week["start"], week["end"]) == (
            NEXT_MONDAY.isoformat(),
            (NEXT_MONDAY + datetime.timedelta(days=6)).isoformat(),
        )
        assert [row["id"] for row in week["appointments"]] == [appointment.pk]

    def test_cancelled_appointments_are_left_out(self, facilitator, schedule, student):
        slot = make_slot(schedule, NEXT_MONDAY, datetime.time(9), datetime.time(10))
        make_appointment(slot, student, status=RequestStatus.CANCELLED)
        day = client_for(facilitator).get(AGENDA_URL, {"date": NEXT_MONDAY.isoformat()}).json()
        assert day["appointments"] == []


class TestCA2Detail:
    def test_shows_the_requester_and_the_need(self, facilitator, appointment, student):
        url = reverse("advisories:agenda-appointment", args=[appointment.pk])

        body = client_for(facilitator).get(url).json()

        assert body["requester"] == student.get_full_name()
        assert body["requester_email"] == student.email
        assert body["requester_program"] == "Ingeniería de Sistemas"
        assert body["need_description"] == "Revisar mi tesis"

    def test_other_users_cannot_see_it(self, appointment, student):
        url = reverse("advisories:agenda-appointment", args=[appointment.pk])
        assert client_for(student).get(url).status_code == 404


class TestCA3Record:
    def record(self, facilitator, appointment, body):
        url = reverse("advisories:agenda-record", args=[appointment.pk])
        return client_for(facilitator).post(url, body, format="json")

    def test_attended_with_notes(self, facilitator, past_appointment):
        response = self.record(
            facilitator, past_appointment, {"attended": True, "result": "Se revisó la bibliografía"}
        )

        assert response.status_code == 200, response.json()
        assert response.json()["status"] == RequestStatus.COMPLETED
        past_appointment.refresh_from_db()
        assert past_appointment.attended is True
        assert past_appointment.result == "Se revisó la bibliografía"

    def test_no_show(self, facilitator, past_appointment):
        response = self.record(facilitator, past_appointment, {"attended": False})
        assert response.status_code == 200
        assert response.json()["attended"] is False

    def test_not_before_the_start(self, facilitator, appointment):
        response = self.record(facilitator, appointment, {"attended": True})
        assert response.status_code == 400
        assert "después de la hora de inicio" in response.json()["detail"][0]

    def test_a_cancelled_appointment_cannot_be_recorded(self, facilitator, schedule, student):
        slot = make_slot(schedule, YESTERDAY, datetime.time(9), datetime.time(10))
        cancelled = make_appointment(slot, student, status=RequestStatus.CANCELLED)
        response = self.record(facilitator, cancelled, {"attended": True})
        assert response.status_code == 400
        assert response.json()["detail"] == [
            "No se puede registrar el resultado de una cita cancelada."
        ]
