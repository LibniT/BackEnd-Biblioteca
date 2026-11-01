"""HU-08 · Consultar el estado de mis solicitudes (CA1-CA3)."""

import datetime

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import RequestStatus, RequestType
from apps.core.tests.test_requests_contract import make_advisory, make_space_reservation
from apps.tablets.tests.conftest import make_loan, make_tablet
from apps.trainings.services import APPROVE, PROPOSE_DATE, transition
from apps.trainings.tests.conftest import a_business_day, client_for, make_training, make_user

pytestmark = pytest.mark.django_db

LIST_URL = reverse("core:my-request-list")


def detail_url(pk):
    return reverse("core:my-request-detail", args=[pk])


@pytest.fixture
def user():
    return make_user("estudiante@unicesar.edu.co")


class TestAccess:
    def test_anonymous_gets_401(self):
        assert APIClient().get(LIST_URL).status_code == 401
        assert APIClient().get(detail_url(1)).status_code == 401

    @pytest.mark.parametrize("role", [None, "Personal autorizado", "Administrador"])
    def test_everyone_only_sees_their_own(self, role):
        owner = make_user("duena@unicesar.edu.co")
        make_training(owner)
        viewer = make_user("viewer@unicesar.edu.co", role=role)

        response = client_for(viewer).get(LIST_URL)

        assert response.status_code == 200
        assert response.json()["results"] == []


class TestCA1EveryRequestWithItsStatus:
    def test_lists_all_services_newest_first(self, user):
        training = make_training(user, status=RequestStatus.APPROVED)
        advisory = make_advisory(user, status=RequestStatus.CANCELLED)
        reservation = make_space_reservation(user, status=RequestStatus.REJECTED)
        loan = make_loan(make_tablet("T-01"), user, status=RequestStatus.PENDING)

        response = client_for(user).get(LIST_URL)

        assert response.status_code == 200
        rows = response.json()["results"]
        assert [(row["id"], row["status_label"]) for row in rows] == [
            (loan.service_request_id, "Pendiente"),
            (reservation.service_request_id, "Rechazada"),
            (advisory.service_request_id, "Cancelada"),
            (training.service_request_id, "Aprobada"),
        ]
        assert "message" not in response.json()
        assert rows[0]["title"] == "Préstamo de tablet T-01"
        assert rows[0]["service"] == RequestType.TABLET_LOAN

    def test_filters(self, user):
        make_training(user, status=RequestStatus.APPROVED)
        make_training(user, status=RequestStatus.PENDING)
        make_space_reservation(user, status=RequestStatus.APPROVED)
        client = client_for(user)

        def count(**params):
            return client.get(LIST_URL, params).json()["count"]

        assert count(status=RequestStatus.APPROVED) == 2
        assert count(service=RequestType.TRAINING) == 2
        assert count(status=RequestStatus.APPROVED, service=RequestType.SPACE_RESERVATION) == 1

    @pytest.mark.parametrize(
        ("params", "field"), [({"status": "X"}, "status"), ({"service": "X"}, "service")]
    )
    def test_invalid_filter_is_400(self, user, params, field):
        response = client_for(user).get(LIST_URL, params)

        assert response.status_code == 400
        assert field in response.json()

    def test_query_count_is_fixed(self, user, django_assert_max_num_queries):
        for _ in range(5):
            make_training(user)
            make_space_reservation(user)
        make_advisory(user)
        make_loan(make_tablet("T-02"), user)
        client = client_for(user)

        with django_assert_max_num_queries(4):
            response = client.get(LIST_URL)

        assert response.json()["count"] == 12


class TestCA2DetailWithHistory:
    def test_training_detail(self, user):
        staff = make_user("formacion@unicesar.edu.co", role="Personal autorizado")
        training = make_training(user)
        transition(
            training,
            PROPOSE_DATE,
            staff,
            proposed_date=a_business_day() + datetime.timedelta(days=7),
            proposed_time=datetime.time(12),
        )

        response = client_for(user).get(detail_url(training.service_request_id))

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == RequestStatus.RESCHEDULE_PROPOSED
        assert body["status_label"] == "Nueva fecha propuesta"
        assert body["details"]["training_line"] == "Bases de datos académicas"
        assert body["details"]["proposed_time"] == "12:00:00"
        assert [entry["new_status"] for entry in body["history"]] == [
            RequestStatus.RESCHEDULE_PROPOSED
        ]
        assert body["history"][0]["changed_by"] == "Ana Pérez"

    def test_closed_request_shows_when_it_closed(self, user):
        staff = make_user("formacion@unicesar.edu.co", role="Personal autorizado")
        training = make_training(user)
        transition(training, APPROVE, staff)

        body = client_for(user).get(detail_url(training.service_request_id)).json()

        assert body["status_label"] == "Aprobada"
        assert body["closed_at"] is None

    @pytest.mark.parametrize(
        ("make", "key"),
        [
            (make_advisory, "topic"),
            (make_space_reservation, "space"),
            (lambda user: make_loan(make_tablet("T-03"), user), "tablet"),
        ],
    )
    def test_other_services_show_their_data(self, user, make, key):
        detail = make(user)

        body = client_for(user).get(detail_url(detail.service_request_id)).json()

        assert key in body["details"]

    def test_someone_elses_request_is_404(self, user):
        other = make_training(make_user("otro@unicesar.edu.co"))

        assert client_for(user).get(detail_url(other.service_request_id)).status_code == 404

    def test_missing_request_is_404(self, user):
        assert client_for(user).get(detail_url(999999)).status_code == 404


class TestCA3NoRequests:
    def test_empty_list_has_a_message(self, user):
        response = client_for(user).get(LIST_URL)

        assert response.status_code == 200
        assert response.json() == {
            "count": 0,
            "next": None,
            "previous": None,
            "results": [],
            "message": "Aún no tienes solicitudes.",
        }
