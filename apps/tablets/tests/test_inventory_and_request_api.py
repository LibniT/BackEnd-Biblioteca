"""HU-21 · Inventario de tablets y HU-22 · Solicitar préstamo."""

import datetime

import pytest
from django.urls import reverse

from apps.core.models import RequestStatus, ServiceRequest
from apps.notifications.models import EventType, Notification
from apps.tablets.models import OperationalStatus
from apps.tablets.tests.conftest import (
    EIGHT,
    NEXT_MONDAY,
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
        slots = client_for(student).get(AVAILABILITY_URL, {"date": NEXT_MONDAY}).json()["slots"]
        assert {slot["available"] for slot in slots} == {0}


class TestHU22Availability:
    def test_blocks_of_the_day_with_free_tablets(self, student):
        make_tablet("T-01")
        make_tablet("T-02")
        make_loan(make_tablet("T-03"), student, start=EIGHT, end=TEN)

        body = client_for(student).get(AVAILABILITY_URL, {"date": NEXT_MONDAY}).json()

        assert body["slots"][0] == {"start": "08:00:00", "end": "10:00:00", "available": 2}
        assert body["slots"][1]["available"] == 3
        assert len(body["slots"]) == 5

    def test_a_closed_day_has_no_blocks(self, student):
        sunday = NEXT_MONDAY - datetime.timedelta(days=1)
        body = client_for(student).get(AVAILABILITY_URL, {"date": sunday}).json()
        assert body["slots"] == []
        assert body["message"]


class TestHU22Request:
    def payload(self, **changes):
        return {
            "date": NEXT_MONDAY.isoformat(),
            "start_time": "08:00",
            "accept_terms": True,
            **changes,
        }

    def test_ca1_reserves_a_tablet_until_the_end_of_the_block(self, student):
        make_tablet("T-01")

        response = client_for(student).post(LOANS_URL, self.payload(), format="json")

        assert response.status_code == 201, response.json()
        body = response.json()
        assert (body["tablet"], body["status"]) == ("T-01", RequestStatus.APPROVED)
        assert (body["due_date"], body["due_time"]) == (NEXT_MONDAY.isoformat(), "10:00:00")
        notification = Notification.objects.get(user=student)
        assert notification.event_type == EventType.REQUEST_CREATED
        assert "Reservamos una tablet" in notification.subject

    def test_ca2_no_tablets_is_409_with_the_next_free_blocks(self, student):
        make_loan(make_tablet("T-01"), make_user("otra@unicesar.edu.co", "8200"))

        response = client_for(student).post(LOANS_URL, self.payload(), format="json")

        assert response.status_code == 409
        body = response.json()
        assert body["detail"] == "No hay tablets disponibles en esa franja. Elige otra."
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

    def test_a_block_that_is_not_offered_is_400(self, student):
        make_tablet("T-01")
        response = client_for(student).post(
            LOANS_URL, self.payload(start_time="09:00"), format="json"
        )
        assert response.status_code == 400
        assert response.json()["start_time"] == ["Elige una de las franjas de préstamo ofrecidas."]

    def test_lists_my_loans(self, student):
        make_tablet("T-01")
        client_for(student).post(LOANS_URL, self.payload(), format="json")
        rows = client_for(student).get(LOANS_URL).json()["results"]
        assert [row["tablet"] for row in rows] == ["T-01"]
