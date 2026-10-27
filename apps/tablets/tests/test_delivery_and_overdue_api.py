"""HU-23 · Entrega y devolución y HU-24 · Préstamos vencidos."""

import datetime
from io import StringIO

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.core.models import RequestStatus
from apps.notifications.models import EventType, Notification
from apps.tablets.models import IncidentType, LoanIncident, OperationalStatus
from apps.tablets.selectors import available_tablets
from apps.tablets.tests.conftest import (
    EIGHT,
    NEXT_MONDAY,
    TEN,
    TODAY,
    client_for,
    make_loan,
    make_tablet,
    make_user,
)

pytestmark = pytest.mark.django_db

YESTERDAY = TODAY - datetime.timedelta(days=1)


def deliver_url(loan):
    return reverse("tablets:manage-loan-deliver", args=[loan.pk])


def return_url(loan):
    return reverse("tablets:manage-loan-return", args=[loan.pk])


@pytest.fixture
def tablet():
    return make_tablet("T-01", accessories="Cargador, funda")


class TestSearch:
    def test_by_tablet_user_or_date(self, staff, student, tablet):
        loan = make_loan(tablet, student)
        make_loan(make_tablet("T-02"), make_user("otra@unicesar.edu.co", "8300"), day=YESTERDAY)
        url = reverse("tablets:manage-loan-list")
        client = client_for(staff)

        for params in ({"tablet": "t-01"}, {"user": "estudiante@"}, {"date": NEXT_MONDAY}):
            rows = client.get(url, params).json()["results"]
            assert [row["id"] for row in rows] == [loan.pk], params

    def test_only_loans_staff(self, student):
        assert client_for(student).get(reverse("tablets:manage-loan-list")).status_code == 403


class TestCA1Deliver:
    def test_a_reserved_loan_is_delivered(self, staff, student, tablet):
        loan = make_loan(tablet, student)

        response = client_for(staff).post(
            deliver_url(loan), {"device_condition": "GOOD", "accessories": "Cargador, funda"}
        )

        assert response.status_code == 200, response.json()
        body = response.json()
        assert body["status"] == RequestStatus.IN_PROGRESS
        assert body["delivery"]["accessories"] == "Cargador, funda"
        assert body["delivery"]["responsible"] == staff.get_full_name()

    @pytest.mark.parametrize("status", [RequestStatus.IN_PROGRESS, RequestStatus.COMPLETED])
    def test_only_reserved_loans(self, staff, student, tablet, status):
        loan = make_loan(tablet, student, status=status)
        response = client_for(staff).post(deliver_url(loan), {"device_condition": "GOOD"})
        assert response.status_code == 400
        assert response.json()["detail"] == ["Solo se puede entregar un préstamo reservado."]


class TestReturn:
    def test_ca2_closes_the_loan_and_frees_the_tablet(self, staff, student, tablet):
        loan = make_loan(tablet, student, status=RequestStatus.IN_PROGRESS)

        response = client_for(staff).post(return_url(loan), {"device_condition": "GOOD"})

        assert response.status_code == 200, response.json()
        body = response.json()
        assert body["status"] == RequestStatus.COMPLETED
        assert body["return_record"]["is_late"] is False
        assert body["incidents"] == []
        start = datetime.datetime.combine(NEXT_MONDAY, EIGHT)
        assert tablet in available_tablets(start, datetime.datetime.combine(NEXT_MONDAY, TEN))

    def test_ca3_damage_and_missing_accessories_create_incidents(self, staff, student, tablet):
        loan = make_loan(tablet, student, status=RequestStatus.IN_PROGRESS)

        response = client_for(staff).post(
            return_url(loan),
            {
                "device_condition": "DAMAGED",
                "damage_description": "Pantalla rota",
                "missing_accessories": "Funda",
            },
        )

        assert response.status_code == 200
        kinds = {row["incident_type"]: row["description"] for row in response.json()["incidents"]}
        assert kinds == {
            IncidentType.DAMAGE: "Pantalla rota",
            IncidentType.MISSING_ACCESSORY: "Funda",
        }
        tablet.refresh_from_db()
        assert tablet.operational_status == OperationalStatus.DAMAGED

    def test_ca3_damaged_needs_a_description(self, staff, student, tablet):
        loan = make_loan(tablet, student, status=RequestStatus.IN_PROGRESS)
        response = client_for(staff).post(return_url(loan), {"device_condition": "DAMAGED"})
        assert response.status_code == 400
        assert response.json()["damage_description"] == ["Describe el daño de la tablet."]

    def test_ca4_a_late_return_keeps_the_delay(self, staff, student, tablet):
        loan = make_loan(tablet, student, day=YESTERDAY, status=RequestStatus.OVERDUE)

        body = client_for(staff).post(return_url(loan), {"device_condition": "GOOD"}).json()

        assert body["return_record"]["is_late"] is True
        assert body["return_record"]["late_minutes"] > 12 * 60
        assert [row["incident_type"] for row in body["incidents"]] == [IncidentType.LATE_RETURN]

    def test_only_delivered_loans(self, staff, student, tablet):
        loan = make_loan(tablet, student)
        response = client_for(staff).post(return_url(loan), {"device_condition": "GOOD"})
        assert response.status_code == 400


class TestHU24Overdue:
    def run(self):
        out = StringIO()
        call_command("check_overdue_loans", stdout=out)
        return out.getvalue()

    def test_ca1_ca2_marks_overdue_and_alerts_once(self, staff, student, tablet):
        loan = make_loan(tablet, student, day=YESTERDAY, status=RequestStatus.IN_PROGRESS)

        assert self.run() == "Préstamos vencidos: 1\n"

        loan.refresh_from_db()
        assert loan.service_request.status == RequestStatus.OVERDUE
        assert LoanIncident.objects.get(loan=loan).incident_type == IncidentType.OVERDUE
        user_alert = Notification.objects.get(user=student)
        assert user_alert.event_type == EventType.LOAN_OVERDUE_USER
        staff_alert = Notification.objects.get(user=staff)
        assert staff_alert.event_type == EventType.LOAN_OVERDUE_STAFF
        assert student.email in staff_alert.body

        assert self.run() == "Préstamos vencidos: 0\n"
        assert Notification.objects.count() == 2
        assert LoanIncident.objects.count() == 1

    def test_ca3_nothing_overdue_generates_nothing(self, staff, student, tablet):
        make_loan(tablet, student, status=RequestStatus.IN_PROGRESS)  # due next week
        make_loan(make_tablet("T-02"), student, day=YESTERDAY)  # reserved, never delivered

        assert self.run() == "Préstamos vencidos: 0\n"
        assert not Notification.objects.exists()
        assert not LoanIncident.objects.exists()

    def test_incidents_endpoint_filters_by_type_and_dates(self, staff, student, tablet):
        loan = make_loan(tablet, student, day=YESTERDAY, status=RequestStatus.IN_PROGRESS)
        self.run()
        LoanIncident.objects.create(
            loan=loan, incident_type=IncidentType.DAMAGE, description="Golpe", reported_by=staff
        )
        url = reverse("tablets:incident-list")
        client = client_for(staff)

        rows = client.get(url, {"type": "OVERDUE"}).json()["results"]
        assert [row["incident_type"] for row in rows] == [IncidentType.OVERDUE]
        assert rows[0]["reported_by"] is None
        assert len(client.get(url, {"from": TODAY, "to": TODAY}).json()["results"]) == 2
        assert client.get(url, {"from": NEXT_MONDAY}).json()["results"] == []
        assert client_for(student).get(url).status_code == 403
