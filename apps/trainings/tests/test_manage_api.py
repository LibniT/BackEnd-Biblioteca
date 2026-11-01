"""HU-12 · Gestionar solicitudes de formación por API (CA1-CA4)."""

import datetime

import pytest
from django.core import mail
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import RequestStatus
from apps.trainings.tests.conftest import (
    a_business_day,
    client_for,
    make_line,
    make_training,
    make_user,
)

pytestmark = pytest.mark.django_db

INBOX_URL = reverse("trainings:request-inbox")
NOON = datetime.time(12, 0)


def manage_url(training, action=None):
    if action is None:
        return reverse("trainings:request-manage-detail", args=[training.service_request_id])
    return reverse(f"trainings:request-manage-{action}", args=[training.service_request_id])


def own_url(training, action):
    return reverse(f"trainings:request-{action}", args=[training.service_request_id])


def status_of(training):
    training.service_request.refresh_from_db()
    return training.service_request.status


@pytest.fixture
def training(requester):
    return make_training(requester)


class TestAccess:
    def test_anonymous_gets_401(self, training):
        assert APIClient().get(INBOX_URL).status_code == 401
        assert APIClient().post(manage_url(training, "approve")).status_code == 401
        assert APIClient().post(own_url(training, "accept-date")).status_code == 401

    def test_student_gets_403_on_staff_endpoints(self, requester, training):
        client = client_for(requester)
        assert client.get(INBOX_URL).status_code == 403
        assert client.get(manage_url(training)).status_code == 403
        assert client.post(manage_url(training, "approve")).status_code == 403
        assert status_of(training) == RequestStatus.PENDING

    @pytest.mark.parametrize("who", ["staff", "admin_user"])
    def test_staff_and_admin_see_the_inbox(self, request, who, training):
        response = client_for(request.getfixturevalue(who)).get(INBOX_URL)

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["id"] == training.service_request_id
        assert row["status"] == RequestStatus.PENDING
        assert row["requester"]["email"] == "estudiante@unicesar.edu.co"

    def test_unknown_request_is_404(self, staff):
        client = client_for(staff)
        assert (
            client.get(reverse("trainings:request-manage-detail", args=[999999])).status_code == 404
        )
        assert (
            client.post(reverse("trainings:request-manage-approve", args=[999999])).status_code
            == 404
        )


class TestInbox:
    def test_filters(self, staff, requester):
        apa = make_line("Normas APA")
        day = a_business_day()
        approved = make_training(
            requester, status=RequestStatus.APPROVED, line=apa, desired_date=day
        )
        approved.responsible = staff
        approved.save()
        make_training(requester, desired_date=day + datetime.timedelta(days=7))
        client = client_for(staff)

        def ids(**params):
            return [row["id"] for row in client.get(INBOX_URL, params).json()["results"]]

        assert ids(status=RequestStatus.APPROVED) == [approved.service_request_id]
        assert ids(line=apa.pk) == [approved.service_request_id]
        assert ids(responsible=str(staff.pk)) == [approved.service_request_id]
        # Both ends of the range are included.
        assert ids(**{"from": day.isoformat(), "to": day.isoformat()}) == [
            approved.service_request_id
        ]

    @pytest.mark.parametrize(
        ("params", "field"),
        [
            ({"status": "LOST"}, "status"),
            ({"from": "2026-13-01"}, "from"),
            ({"from": "2026-11-20", "to": "2026-11-10"}, "to"),
            ({"line": "abc"}, "line"),
        ],
    )
    def test_invalid_filters_are_400_in_spanish(self, staff, params, field):
        response = client_for(staff).get(INBOX_URL, params)

        assert response.status_code == 400
        assert field in response.json()

    def test_query_count_does_not_grow_with_rows(
        self, staff, requester, django_assert_max_num_queries
    ):
        for _ in range(12):
            training = make_training(requester)
            training.responsible = staff
            training.save()

        with django_assert_max_num_queries(6):
            response = client_for(staff).get(INBOX_URL)

        assert len(response.json()["results"]) == 12

    def test_detail_includes_the_history(self, staff, training):
        client_for(staff).post(manage_url(training, "approve"), {"reason": "Hay sala."})

        body = client_for(staff).get(manage_url(training)).json()

        assert body["objective"] == training.objective
        assert [entry["new_status"] for entry in body["history"]] == [RequestStatus.APPROVED]
        assert body["history"][0]["reason"] == "Hay sala."
        assert body["history"][0]["changed_by"] == "Marta Pérez"


class TestCA1Decisions:
    def test_approve(self, staff, training):
        response = client_for(staff).post(manage_url(training, "approve"))

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.APPROVED

    def test_propose_date(self, staff, training):
        day = a_business_day() + datetime.timedelta(days=7)

        response = client_for(staff).post(
            manage_url(training, "propose-date"),
            {"proposed_date": day.isoformat(), "proposed_time": "12:00"},
        )

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.RESCHEDULE_PROPOSED
        assert response.json()["proposed_date"] == day.isoformat()

    def test_propose_date_needs_date_and_time(self, staff, training):
        response = client_for(staff).post(manage_url(training, "propose-date"), {})

        assert response.status_code == 400
        assert response.json() == {
            "proposed_date": ["Indica la fecha propuesta."],
            "proposed_time": ["Indica la hora propuesta."],
        }

    def test_invalid_transition_is_409(self, staff, requester):
        training = make_training(requester, status=RequestStatus.APPROVED)

        response = client_for(staff).post(manage_url(training, "approve"))

        assert response.status_code == 409
        assert response.json() == {
            "detail": "No se puede aprobar una solicitud en estado aprobada."
        }


class TestCA2RejectNeedsAReason:
    def test_without_reason_is_400(self, staff, training):
        response = client_for(staff).post(manage_url(training, "reject"), {"reason": ""})

        assert response.status_code == 400
        assert response.json() == {"reason": ["Indica el motivo."]}
        assert status_of(training) == RequestStatus.PENDING

    def test_with_reason(self, staff, training):
        response = client_for(staff).post(
            manage_url(training, "reject"), {"reason": "No hay salas."}
        )

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.REJECTED


class TestCA3AssignRecordAndClose:
    def test_full_flow_closes_and_notifies(
        self, staff, requester, django_capture_on_commit_callbacks
    ):
        training = make_training(requester, status=RequestStatus.APPROVED)
        client = client_for(staff)

        assigned = client.post(manage_url(training, "assign"), {"responsible": str(staff.pk)})
        with django_capture_on_commit_callbacks(execute=True):
            closed = client.post(
                manage_url(training, "close"),
                {"result": "Se explicó Scopus.", "actual_participants": 18},
            )

        assert assigned.status_code == 200
        assert assigned.json()["responsible"]["name"] == "Marta Pérez"
        assert closed.status_code == 200
        assert closed.json()["status"] == RequestStatus.COMPLETED
        assert closed.json()["actual_participants"] == 18
        assert mail.outbox[-1].to == [requester.email]

    def test_assigning_a_non_staff_user_is_400(self, staff, training, requester):
        response = client_for(staff).post(
            manage_url(training, "assign"), {"responsible": str(requester.pk)}
        )

        assert response.status_code == 400
        assert "responsible" in response.json()

    def test_close_needs_result_and_participants(self, staff, requester):
        training = make_training(requester, status=RequestStatus.APPROVED)

        response = client_for(staff).post(manage_url(training, "close"), {})

        assert response.status_code == 400
        assert set(response.json()) == {"result", "actual_participants"}


class TestCA4RequesterAnswersTheProposal:
    @pytest.fixture
    def proposed(self, requester):
        training = make_training(requester, status=RequestStatus.RESCHEDULE_PROPOSED)
        training.proposed_date = a_business_day() + datetime.timedelta(days=7)
        training.proposed_time = NOON
        training.save()
        return training

    def test_requester_accepts(self, requester, proposed):
        response = client_for(requester).post(own_url(proposed, "accept-date"))

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.APPROVED
        assert response.json()["desired_date"] == proposed.proposed_date.isoformat()

    def test_requester_declines(self, requester, proposed):
        response = client_for(requester).post(own_url(proposed, "decline-date"))

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.PENDING

    @pytest.mark.parametrize("action", ["accept-date", "decline-date", "cancel"])
    def test_someone_else_gets_404(self, proposed, staff, action):
        other = make_user("otro@unicesar.edu.co")

        assert client_for(other).post(own_url(proposed, action), {"reason": "x"}).status_code == 404
        assert client_for(staff).post(own_url(proposed, action), {"reason": "x"}).status_code == 404
        assert status_of(proposed) == RequestStatus.RESCHEDULE_PROPOSED

    def test_requester_cancels_with_a_reason(self, requester, training):
        response = client_for(requester).post(
            own_url(training, "cancel"), {"reason": "Ya no la necesito."}
        )

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.CANCELLED

    def test_own_list_shows_the_proposed_date(self, requester, proposed):
        response = client_for(requester).get(reverse("trainings:request-list"))

        row = response.json()["results"][0]
        assert row["status"] == RequestStatus.RESCHEDULE_PROPOSED
        assert row["proposed_date"] == proposed.proposed_date.isoformat()
