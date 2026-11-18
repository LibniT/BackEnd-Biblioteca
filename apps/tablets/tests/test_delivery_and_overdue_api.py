"""HU-23 · Entrega y devolución y HU-24 · Préstamos vencidos."""

import datetime
from io import StringIO
from unittest import mock

import pytest
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone

from apps.core.models import RequestStatus
from apps.notifications.models import EventType, Notification
from apps.tablets import services
from apps.tablets.models import IncidentType, LoanIncident, OperationalStatus
from apps.tablets.selectors import free_count
from apps.tablets.tests.conftest import (
    EIGHT,
    LOAN_DAY,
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

        for params in ({"tablet": "t-01"}, {"user": "estudiante@"}, {"date": LOAN_DAY}):
            rows = client.get(url, params).json()["results"]
            assert [row["id"] for row in rows] == [loan.pk], params

    def test_free_text_search_includes_the_filing_number(self, staff, student, tablet):
        loan = make_loan(tablet, student)
        other = make_loan(make_tablet("T-02"), make_user("otra@unicesar.edu.co", "8300"))
        url = reverse("tablets:manage-loan-list")
        client = client_for(staff)

        # A bare number would also match identification numbers, so the test uses TB-.
        for term in (f"TB-{loan.pk}", f"tb-{loan.pk}", "T-01", "estudiante@"):
            rows = client.get(url, {"search": term}).json()["results"]
            assert [row["id"] for row in rows] == [loan.pk], term
        assert client.get(url, {"search": "T-02"}).json()["results"][0]["id"] == other.pk

    def test_several_statuses_and_incidents(self, staff, student, tablet):
        pending = make_loan(tablet, student, status=RequestStatus.PENDING)
        approved = make_loan(make_tablet("T-02"), student, day=YESTERDAY)
        overdue = make_loan(make_tablet("T-03"), student, status=RequestStatus.OVERDUE)
        LoanIncident.objects.create(
            loan=overdue,
            incident_type=IncidentType.OVERDUE,
            description="No volvió.",
            reported_by=staff,
        )
        url = reverse("tablets:manage-loan-list")
        client = client_for(staff)

        def ids(params):
            return {row["id"] for row in client.get(url, params).json()["results"]}

        assert ids({"status": "PENDING,APPROVED"}) == {pending.pk, approved.pk}
        assert ids({"has_incident": "true"}) == {overdue.pk}
        assert ids({"has_incident": "false"}) == {pending.pk, approved.pk}
        response = client.get(url, {"status": "PENDING,NADA"})
        assert response.status_code == 400
        assert "NADA" in response.json()["status"][0]

    def test_only_loans_staff(self, student):
        assert client_for(student).get(reverse("tablets:manage-loan-list")).status_code == 403


class TestCA1Deliver:
    def test_the_scanned_tablet_is_assigned_and_delivered(self, staff, student, tablet):
        loan = make_loan(None, student)

        response = client_for(staff).post(
            deliver_url(loan),
            {"tablet": "T-01", "device_condition": "GOOD", "accessories": "Cargador, funda"},
        )

        assert response.status_code == 200, response.json()
        body = response.json()
        assert (body["status"], body["tablet"]) == (RequestStatus.IN_PROGRESS, "T-01")
        assert body["delivery"]["accessories"] == "Cargador, funda"
        assert body["delivery"]["responsible"] == staff.get_full_name()

    def test_the_tablet_is_required(self, staff, student, tablet):
        loan = make_loan(None, student)
        response = client_for(staff).post(deliver_url(loan), {"device_condition": "GOOD"})
        assert response.status_code == 400
        assert "tablet" in response.json()

    @pytest.mark.parametrize("status", [RequestStatus.IN_PROGRESS, RequestStatus.COMPLETED])
    def test_only_reserved_loans(self, staff, student, tablet, status):
        loan = make_loan(tablet, student, status=status)
        response = client_for(staff).post(
            deliver_url(loan), {"tablet": "T-01", "device_condition": "GOOD"}
        )
        assert response.status_code == 400
        assert response.json()["detail"] == ["Solo se puede entregar un préstamo reservado."]

    def test_not_a_damaged_tablet(self, staff, student, tablet):
        loan = make_loan(None, student)
        tablet.operational_status = OperationalStatus.DAMAGED
        tablet.save()

        response = client_for(staff).post(
            deliver_url(loan), {"tablet": "T-01", "device_condition": "GOOD"}
        )

        assert response.status_code == 400
        assert response.json()["tablet"] == ["Esa tablet no está operativa."]

    def test_not_a_tablet_that_is_out(self, staff, student, tablet):
        make_loan(tablet, make_user("otra@unicesar.edu.co", "8300"), status=RequestStatus.OVERDUE)
        loan = make_loan(None, student)

        response = client_for(staff).post(
            deliver_url(loan), {"tablet": "T-01", "device_condition": "GOOD"}
        )

        assert response.status_code == 400
        assert response.json()["tablet"] == ["Esa tablet está prestada en este momento."]

    def test_unknown_code(self, staff, student, tablet):
        loan = make_loan(None, student)
        response = client_for(staff).post(
            deliver_url(loan), {"tablet": "NO-EXISTE", "device_condition": "GOOD"}
        )
        assert response.json()["tablet"] == ["No existe una tablet con ese código."]


class TestReturn:
    def test_ca2_closes_the_loan_and_frees_the_tablet(self, staff, student, tablet):
        loan = make_loan(tablet, student, status=RequestStatus.IN_PROGRESS)

        response = client_for(staff).post(return_url(loan), {"device_condition": "GOOD"})

        assert response.status_code == 200, response.json()
        body = response.json()
        assert body["status"] == RequestStatus.COMPLETED
        assert body["return_record"]["is_late"] is False
        assert body["incidents"] == []
        start = datetime.datetime.combine(LOAN_DAY, EIGHT)
        assert free_count(start, datetime.datetime.combine(LOAN_DAY, TEN)) == 1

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

    def test_the_same_day_counts_only_once_the_due_time_passed(self, student, tablet):
        now = timezone.localtime()
        if now.time() < datetime.time(0, 2) or now.time() > datetime.time(23, 57):
            pytest.skip("Too close to midnight to build a same-day loan.")
        past = (now - datetime.timedelta(minutes=1)).time()
        future = (now + datetime.timedelta(minutes=2)).time()
        start = datetime.time(0, 0)
        due = make_loan(
            tablet, student, day=TODAY, start=start, end=past, status=RequestStatus.IN_PROGRESS
        )
        not_yet = make_loan(
            make_tablet("T-02"),
            student,
            day=TODAY,
            start=start,
            end=future,
            status=RequestStatus.IN_PROGRESS,
        )

        assert self.run() == "Préstamos vencidos: 1\n"
        due.refresh_from_db()
        not_yet.refresh_from_db()
        assert due.service_request.status == RequestStatus.OVERDUE
        assert not_yet.service_request.status == RequestStatus.IN_PROGRESS

    def test_one_failing_loan_does_not_stop_the_others(self, student, tablet):
        first = make_loan(tablet, student, day=YESTERDAY, status=RequestStatus.IN_PROGRESS)
        second = make_loan(
            make_tablet("T-02"), student, day=YESTERDAY, status=RequestStatus.IN_PROGRESS
        )
        real = services._loan_context

        def broken_for_first(loan):
            if loan.pk == first.pk:
                raise RuntimeError("boom")
            return real(loan)

        out = StringIO()
        with mock.patch.object(services, "_loan_context", broken_for_first):
            with pytest.raises(CommandError):
                call_command("check_overdue_loans", stdout=out)

        assert out.getvalue() == "Préstamos vencidos: 1\n"
        first.refresh_from_db()
        second.refresh_from_db()
        assert first.service_request.status == RequestStatus.IN_PROGRESS  # rolled back
        assert second.service_request.status == RequestStatus.OVERDUE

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
        assert client.get(url, {"from": LOAN_DAY}).json()["results"] == []
        assert client_for(student).get(url).status_code == 403
