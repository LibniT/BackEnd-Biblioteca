"""HU-12, CA3 · The staff pick a valid responsible without seeing every user."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Permission, Role, User, UserType

from .conftest import client_for, make_user

pytestmark = pytest.mark.django_db

URL = reverse("trainings:request-responsibles")


@pytest.fixture
def staff():
    return make_user("personal@unicesar.edu.co", role="Personal autorizado", first_name="Bea")


class TestEligibleResponsibles:
    def test_lists_only_people_who_can_manage_trainings(self, staff):
        colleague = make_user("colega@unicesar.edu.co", role="Personal autorizado")
        admin = make_user("admin@unicesar.edu.co", role="Administrador")
        superuser = User.objects.create_superuser("root@unicesar.edu.co", institutional_id="0")
        make_user("estudiante@unicesar.edu.co")
        make_user("facilitador@unicesar.edu.co", role="Facilitador")
        make_user("inactivo@unicesar.edu.co", role="Personal autorizado", is_active=False)

        response = client_for(staff).get(URL)

        assert response.status_code == 200
        ids = {row["id"] for row in response.json()}
        assert ids == {str(user.pk) for user in (staff, colleague, admin, superuser)}

    def test_a_deactivated_role_does_not_count(self, staff):
        role = Role.objects.create(name="Temporal")
        role.role_permissions.create(
            permission=Permission.objects.get(code="trainings.manage_requests")
        )
        user = make_user("temporal@unicesar.edu.co", role="Temporal")
        role.is_active = False
        role.save()

        ids = {row["id"] for row in client_for(staff).get(URL).json()}

        assert str(user.pk) not in ids

    def test_exposes_only_id_and_name(self, staff):
        row = client_for(staff).get(URL).json()[0]

        assert set(row) == {"id", "name"}

    def test_every_listed_person_can_be_assigned(self, staff):
        """The list and services._check_responsible() follow the same rule."""
        colleague = make_user("colega@unicesar.edu.co", role="Personal autorizado")
        for row in client_for(staff).get(URL).json():
            assert User.objects.get(pk=row["id"]).has_perm("trainings.manage_requests")
        assert colleague.has_perm("trainings.manage_requests")

    @pytest.mark.parametrize("role", [None, "Facilitador", "Responsable de préstamos"])
    def test_without_manage_requests_is_403(self, role):
        user = make_user("x@unicesar.edu.co", role=role, user_type=UserType.STUDENT)
        assert client_for(user).get(URL).status_code == 403

    def test_anonymous_is_401(self):
        assert APIClient().get(URL).status_code == 401

    def test_the_general_user_search_stays_admin_only(self, staff):
        assert client_for(staff).get(reverse("core:user-search")).status_code == 403
