"""2.2.0 · Lo que pidió el equipo de la app móvil: buscar personas sin el permiso de roles,
ids estables, la firma del personal, el total de tablets y los plazos públicos."""

import pytest
from django.urls import reverse

from apps.core.models import UserType
from apps.core.tests.test_requests_contract import make_advisory, make_space_reservation
from apps.system_config.models import GeneralParameter
from apps.tablets.tests.conftest import make_tablet
from apps.trainings.tests.conftest import client_for, make_user

pytestmark = pytest.mark.django_db

LOOKUP_URL = reverse("core:person-lookup")


@pytest.fixture
def ana():
    return make_user(
        "ana.perez@unicesar.edu.co", first_name="Ana", last_name="Pérez", phone="3001234567"
    )


class TestPersonLookup:
    @pytest.mark.parametrize("role", ["gestor_espacios", "facilitador", "administrador"])
    def test_staff_find_someone_with_only_the_basics(self, role, ana):
        staff = make_user(
            f"{role}@unicesar.edu.co", role=role, first_name="Luis", last_name="Gómez"
        )

        response = client_for(staff).get(LOOKUP_URL, {"search": "pérez"})

        assert response.status_code == 200, response.json()
        assert response.json()["results"] == [
            {
                "id": str(ana.pk),
                "full_name": "Ana Pérez",
                "email": "ana.perez@unicesar.edu.co",
                "user_type": UserType.STUDENT,
            }
        ]

    def test_the_community_cannot(self, ana):
        other = make_user("otro@unicesar.edu.co")
        assert client_for(other).get(LOOKUP_URL, {"search": "ana"}).status_code == 403

    def test_inactive_accounts_are_left_out(self, ana):
        ana.is_active = False
        ana.save(update_fields=["is_active"])
        staff = make_user("luis@unicesar.edu.co", role="gestor_espacios")

        response = client_for(staff).get(LOOKUP_URL, {"search": "ana.perez"})

        assert response.json()["results"] == []

    def test_at_least_three_characters(self, ana):
        staff = make_user("luis@unicesar.edu.co", role="gestor_espacios")
        response = client_for(staff).get(LOOKUP_URL, {"search": "an"})
        assert response.status_code == 400
        assert "search" in response.json()


class TestStableIds:
    def test_a_reservation_detail_has_the_space_id_and_resources(self, ana):
        reservation = make_space_reservation(ana)
        reservation.support_resources = ["HDMI"]
        reservation.additional_requirements = "Mesa en U"
        reservation.save()

        details = (
            client_for(ana)
            .get(reverse("core:my-request-detail", args=[reservation.service_request_id]))
            .json()["details"]
        )

        assert details["space_id"] == reservation.space_id
        assert (details["support_resources"], details["additional_requirements"]) == (
            ["HDMI"],
            "Mesa en U",
        )

    def test_the_advisory_inbox_and_detail_have_the_facilitator_id(self, ana):
        facilitator = make_user("luis@unicesar.edu.co", role="facilitador", last_name="Gómez")
        admin = make_user("admin@unicesar.edu.co", role="administrador")
        appointment = make_advisory(ana)
        appointment.facilitator = facilitator
        appointment.save()

        inbox = client_for(admin).get(reverse("advisories:manage-appointment-list")).json()
        details = (
            client_for(ana)
            .get(reverse("core:my-request-detail", args=[appointment.service_request_id]))
            .json()["details"]
        )

        assert inbox["results"][0]["facilitator_id"] == str(facilitator.pk)
        assert details["facilitator_id"] == str(facilitator.pk)


def test_availability_says_how_many_tablets_there_are(ana):
    make_tablet("T-01")
    make_tablet("T-02")

    body = client_for(ana).get(reverse("tablets:availability")).json()

    assert body["total"] == 2


def test_the_rules_are_public_and_follow_the_parameters(api_client):
    for code, value in [
        ("cancel-min-hours", "48"),
        ("advisory-duration-minutes", "45"),
        ("advisory-max-group", "8"),
        ("attendance-qr-hours", "6"),
    ]:
        assert GeneralParameter.objects.filter(code=code).update(value=value) == 1, code

    response = api_client.get(reverse("system_config:rules"))

    assert response.status_code == 200
    body = response.json()
    assert body["cancel_min_hours"] == 48
    assert (
        body["advisory_duration_minutes"],
        body["advisory_max_group"],
        body["attendance_qr_hours"],
    ) == (45, 8, 6)
    assert set(body) == {
        "min_notice_days",
        "cancel_min_hours",
        "tablet_loan_hours",
        "tablet_max_loan_hours",
        "tablet_max_days_ahead",
        "tablet_pickup_minutes",
        "advisory_duration_minutes",
        "advisory_max_group",
        "attendance_qr_hours",
    }
