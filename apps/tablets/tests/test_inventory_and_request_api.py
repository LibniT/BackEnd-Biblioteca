"""HU-21 · Inventario de tablets y HU-22 · Solicitar préstamo."""

import datetime

import pytest
from django.urls import reverse

from apps.core.models import RequestStatus, ServiceRequest
from apps.notifications.models import EventType, Notification
from apps.tablets.models import OperationalStatus
from apps.tablets.tests.conftest import (
    EIGHT,
    LOAN_DAY,
    TEN,
    client_for,
    make_loan,
    make_tablet,
    make_user,
)

pytestmark = pytest.mark.django_db

TABLETS_URL = reverse("tablets:manage-tablet-list")
AVAILABILITY_URL = reverse("tablets:availability")
LOANS_URL = reverse("tablets:loan-list")


class TestHU21Inventory:
    def test_permissions(self, api_client, student):
        assert api_client.get(TABLETS_URL).status_code == 401
        assert client_for(student).get(TABLETS_URL).status_code == 403

    def test_create_with_accessories(self, staff):
        response = client_for(staff).post(
            TABLETS_URL,
            {
                "internal_code": "T-10",
                "serial": "SN-10",
                "model": "iPad",
                "accessories": "Cargador",
            },
        )
        assert response.status_code == 201
        assert response.json()["operational_status"] == OperationalStatus.OPERATIONAL

    def test_ca2_code_and_serial_are_unique(self, staff):
        make_tablet("T-01")
        response = client_for(staff).post(
            TABLETS_URL, {"internal_code": "t-01", "serial": "sn-t-01", "model": "iPad"}
        )
        assert response.status_code == 400
        assert response.json() == {
            "internal_code": ["Ya existe una tablet con este código interno."],
            "serial": ["Ya existe una tablet con este serial."],
        }

    def test_ca3_a_tablet_out_of_service_is_not_available(self, staff, student):
        tablet = make_tablet("T-01")
        url = reverse("tablets:manage-tablet-detail", args=[tablet.pk])

        response = client_for(staff).patch(url, {"operational_status": "MAINTENANCE"})

        assert response.status_code == 200
        slots = client_for(student).get(AVAILABILITY_URL, {"date": LOAN_DAY}).json()["slots"]
        assert {slot["available"] for slot in slots} == {0}


class TestHU22Availability:
    def test_start_times_every_half_hour_with_free_tablets(self, student):
        make_tablet("T-01")
        make_tablet("T-02")
        make_loan(make_tablet("T-03"), student, start=EIGHT, end=TEN)

        body = client_for(student).get(AVAILABILITY_URL, {"date": LOAN_DAY}).json()

        # Opening 7:00-21:00 (table 2.4) and 3-hour loans: 7:00 to 18:00.
        assert body["slots"][0] == {"start": "07:00:00", "end": "10:00:00", "available": 2}
        assert body["slots"][-1]["start"] == "18:00:00"
        assert len(body["slots"]) == 23
        assert body["slots"][6] == {"start": "10:00:00", "end": "13:00:00", "available": 3}

    def test_a_longer_loan_has_fewer_start_times(self, student):
        make_tablet("T-01")
        body = client_for(student).get(AVAILABILITY_URL, {"date": LOAN_DAY, "hours": 4}).json()
        assert body["slots"][-1]["start"] == "17:00:00"

    def test_a_closed_day_has_no_blocks(self, student):
        sunday = LOAN_DAY + datetime.timedelta(days=6 - LOAN_DAY.weekday())
        body = client_for(student).get(AVAILABILITY_URL, {"date": sunday}).json()
        assert body["slots"] == []
        assert body["message"]


class TestHU22Request:
    def payload(self, **changes):
        return {
            "date": LOAN_DAY.isoformat(),
            "start_time": "08:00",
            "accept_terms": True,
            **changes,
        }

    def test_ca1_reserves_three_hours_and_the_tablet_is_assigned_later(self, student):
        make_tablet("T-01")

        response = client_for(student).post(LOANS_URL, self.payload(), format="json")

        assert response.status_code == 201, response.json()
        body = response.json()
        assert (body["tablet"], body["status"]) == (None, RequestStatus.APPROVED)
        assert (body["due_date"], body["due_time"]) == (LOAN_DAY.isoformat(), "11:00:00")
        notification = Notification.objects.get(user=student)
        assert notification.event_type == EventType.REQUEST_CREATED
        assert "Reservamos una tablet" in notification.subject

    def test_ca2_no_tablets_is_409_with_the_next_free_blocks(self, student):
        make_loan(make_tablet("T-01"), make_user("otra@unicesar.edu.co", "8200"))

        response = client_for(student).post(LOANS_URL, self.payload(), format="json")

        assert response.status_code == 409
        body = response.json()
        assert body["detail"] == "No hay tablets disponibles en ese horario. Elige otro."
        assert body["next_slots"][0]["start"] == "10:00"

    @pytest.mark.parametrize("accept", [False, None])
    def test_ca3_without_accepting_the_terms_nothing_is_registered(self, student, accept):
        make_tablet("T-01")
        payload = self.payload(accept_terms=accept)
        if accept is None:
            del payload["accept_terms"]

        response = client_for(student).post(LOANS_URL, payload, format="json")

        assert response.status_code == 400
        assert "accept_terms" in response.json()
        assert not ServiceRequest.objects.exists()

    def test_any_start_time_and_up_to_four_hours(self, student):
        make_tablet("T-01")
        response = client_for(student).post(
            LOANS_URL, self.payload(start_time="09:15", hours=4), format="json"
        )
        assert response.status_code == 201, response.json()
        assert response.json()["due_time"] == "13:15:00"

    def test_more_than_four_hours_is_400(self, student):
        make_tablet("T-01")
        response = client_for(student).post(LOANS_URL, self.payload(hours=5), format="json")
        assert response.status_code == 400
        assert "hours" in response.json()

    def test_lists_my_loans(self, student):
        make_tablet("T-01")
        client_for(student).post(LOANS_URL, self.payload(), format="json")
        rows = client_for(student).get(LOANS_URL).json()["results"]
        assert [(row["tablet"], row["status"]) for row in rows] == [(None, RequestStatus.APPROVED)]
