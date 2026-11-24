"""HU-09 · Gestionar líneas de formación (CA1-CA3)."""

import pytest
from django.db import IntegrityError
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Permission, RequestStatus, Role
from apps.statistics.models import StatisticalRecord
from apps.trainings.models import TrainingLine
from apps.trainings.tests.conftest import (
    TEN,
    a_business_day,
    client_for,
    make_line,
    make_training,
)

pytestmark = pytest.mark.django_db

PUBLIC_URL = reverse("trainings:line-list")
MANAGE_URL = reverse("trainings:line-manage-list")


def detail_url(line):
    return reverse("trainings:line-manage-detail", args=[line.pk])


class TestAccess:
    def test_anyone_sees_only_active_lines_without_personal_data(self):
        make_line("Normas APA", description="Citas y referencias")
        make_line("Gestores bibliográficos", is_active=False)

        response = APIClient().get(PUBLIC_URL)

        assert response.status_code == 200
        assert response.json() == [
            {
                "id": TrainingLine.objects.get(name="Normas APA").pk,
                "name": "Normas APA",
                "description": "Citas y referencias",
            }
        ]

    def test_anonymous_cannot_manage(self):
        assert APIClient().get(MANAGE_URL).status_code == 401

    def test_student_cannot_manage(self, requester):
        assert client_for(requester).post(MANAGE_URL, {"name": "X"}).status_code == 403

    def test_training_staff_cannot_manage_lines(self, staff):
        assert client_for(staff).get(MANAGE_URL).status_code == 403

    def test_admin_lists_active_and_inactive(self, admin_user):
        make_line("Normas APA")
        make_line("Gestores bibliográficos", is_active=False)

        response = client_for(admin_user).get(MANAGE_URL)

        assert response.status_code == 200
        assert [line["name"] for line in response.json()["results"]] == [
            "Gestores bibliográficos",
            "Normas APA",
        ]

    def test_lines_cannot_be_deleted(self, admin_user):
        line = make_line()
        assert client_for(admin_user).delete(detail_url(line)).status_code == 405

    def test_permission_belongs_to_administrador_only(self):
        permission = Permission.objects.get(code="trainings.manage_lines")
        assert set(
            Role.objects.filter(role_permissions__permission=permission).values_list(
                "code", flat=True
            )
        ) == {"administrador"}


class TestCA1CreatedLineIsAvailable:
    def test_created_line_can_be_requested(self, admin_user, requester):
        response = client_for(admin_user).post(
            MANAGE_URL, {"name": "Normas APA", "description": "Citas y referencias"}
        )

        assert response.status_code == 201
        line_id = response.json()["id"]
        assert response.json()["is_active"] is True
        assert line_id in [line["id"] for line in APIClient().get(PUBLIC_URL).json()]
        request = client_for(requester).post(
            reverse("trainings:request-list"),
            {
                "training_line": line_id,
                "modality": "VIRTUAL",
                "desired_date": a_business_day().isoformat(),
                "desired_time": TEN.strftime("%H:%M"),
                "objective": "Citar bien mi tesis",
                "group_or_subject": "Derecho 9A",
                "accept_terms": True,
                "estimated_participants": 12,
            },
        )
        assert request.status_code == 201

    def test_name_is_required(self, admin_user):
        response = client_for(admin_user).post(MANAGE_URL, {"name": ""})

        assert response.status_code == 400
        assert response.json()["name"] == ["El nombre de la línea no puede estar vacío."]


class TestCA2NameMustBeUnique:
    @pytest.mark.parametrize("name", ["Normas APA", "normas apa", "NORMAS APA"])
    def test_repeated_name_is_refused_on_create(self, admin_user, name):
        make_line("Normas APA")

        response = client_for(admin_user).post(MANAGE_URL, {"name": name})

        assert response.status_code == 400
        assert response.json()["name"] == ["Ya existe una línea con ese nombre."]

    def test_repeated_name_is_refused_on_rename(self, admin_user):
        make_line("Normas APA")
        other = make_line("Gestores bibliográficos")

        response = client_for(admin_user).patch(detail_url(other), {"name": "normas APA"})

        assert response.status_code == 400

    def test_keeping_the_own_name_is_fine(self, admin_user):
        line = make_line("Normas APA")

        response = client_for(admin_user).put(
            detail_url(line), {"name": "Normas APA", "description": "Nueva descripción"}
        )

        assert response.status_code == 200
        assert response.json()["description"] == "Nueva descripción"

    def test_the_database_also_refuses_it(self):
        make_line("Normas APA")
        with pytest.raises(IntegrityError):
            TrainingLine.objects.create(name="NORMAS apa")


class TestCA3WarnBeforeDeactivating:
    @pytest.mark.parametrize(
        "status",
        [RequestStatus.PENDING, RequestStatus.RESCHEDULE_PROPOSED, RequestStatus.APPROVED],
    )
    def test_line_with_active_requests_asks_for_confirmation(self, admin_user, requester, status):
        line = make_line()
        make_training(requester, status=status, line=line)
        make_training(requester, status=RequestStatus.PENDING, line=line)

        response = client_for(admin_user).patch(detail_url(line), {"is_active": False})

        assert response.status_code == 409
        assert response.json()["active_requests"] == 2
        assert "?confirm=true" in response.json()["detail"]
        line.refresh_from_db()
        assert line.is_active is True

    def test_confirming_deactivates_it(self, admin_user, requester):
        line = make_line()
        make_training(requester, line=line)

        response = client_for(admin_user).patch(
            f"{detail_url(line)}?confirm=true", {"is_active": False}, format="json"
        )

        assert response.status_code == 200
        line.refresh_from_db()
        assert line.is_active is False
        assert APIClient().get(PUBLIC_URL).json() == []

    def test_closed_requests_do_not_count(self, admin_user, requester):
        line = make_line()
        for status in (RequestStatus.COMPLETED, RequestStatus.REJECTED, RequestStatus.CANCELLED):
            make_training(requester, status=status, line=line)

        response = client_for(admin_user).patch(detail_url(line), {"is_active": False})

        assert response.status_code == 200

    def test_editing_an_active_line_does_not_warn(self, admin_user, requester):
        line = make_line()
        make_training(requester, line=line)

        response = client_for(admin_user).patch(detail_url(line), {"description": "Otra"})

        assert response.status_code == 200

    def test_reactivating_does_not_warn(self, admin_user, requester):
        line = make_line(is_active=False)
        make_training(requester, line=line)

        response = client_for(admin_user).patch(detail_url(line), {"is_active": True})

        assert response.status_code == 200


def test_new_training_request_is_recorded_for_statistics(
    requester, django_capture_on_commit_callbacks
):
    line = make_line()
    with django_capture_on_commit_callbacks(execute=True):
        response = client_for(requester).post(
            reverse("trainings:request-list"),
            {
                "training_line": line.pk,
                "modality": "IN_PERSON",
                "desired_date": a_business_day().isoformat(),
                "desired_time": "10:00",
                "objective": "Buscar en Scopus",
                "group_or_subject": "Ingeniería 5A",
                "accept_terms": True,
                "estimated_participants": 20,
            },
        )

    assert response.status_code == 201
    record = StatisticalRecord.objects.get()
    assert record.service_request_id == response.json()["id"]
    assert record.program == "Ingeniería de Sistemas"
    assert record.final_status == RequestStatus.PENDING
