"""HU-07 · Asignar roles y permisos (RBAC)."""

import uuid

import pytest
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import AccessToken

from apps.advisories.views import MANAGE_ADVISORIES
from apps.core.models import Permission, Role, RolePermission, User, UserRole, UserType
from apps.core.permissions import HasPermissionCode
from apps.core.rbac import (
    ADMIN_ROLE_CODE,
    ADMIN_ROLE_LOCKED,
    FACILITATOR_ROLE_CODE,
    MANAGE_ROLES,
    SPACES_MANAGER_ROLE_CODE,
)
from apps.portal.views import MANAGE_CONTENT, MANAGE_RESOURCES
from apps.spaces.views import MANAGE_RESERVATIONS, MANAGE_SPACES
from apps.system_config.views import MANAGE_PARAMETERS
from apps.tablets.views import MANAGE_LOANS

pytestmark = pytest.mark.django_db

ROLES_URL = reverse("core:role-list")
PERMISSIONS_URL = reverse("core:permission-list")
USERS_URL = reverse("core:user-search")
MY_ACCESS_URL = reverse("core:my-access")

# Every permission the migrations give to the administrador role, sorted by code.
# Add here the permission of each new module (core.0002, portal.0003 and 0004,
# system_config.0002, spaces.0002 and 0003, advisories.0003, tablets.0002, statistics.0003,
# trainings.0002 and 0004).
ADMIN_PERMISSIONS = sorted(
    [
        MANAGE_ROLES,
        MANAGE_CONTENT,
        "portal.manage_home_photos",
        MANAGE_RESOURCES,
        MANAGE_PARAMETERS,
        MANAGE_RESERVATIONS,
        MANAGE_SPACES,
        MANAGE_ADVISORIES,
        MANAGE_LOANS,
        "statistics.view_reports",
        "trainings.manage_lines",
        "trainings.manage_requests",
    ]
)


def user_roles_url(user):
    return reverse("core:user-role-list", kwargs={"user_id": user.pk})


def user_role_url(user, role):
    return reverse("core:user-role-detail", kwargs={"user_id": user.pk, "role_id": role.pk})


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


@pytest.fixture
def admin_role():
    # Seeded by core.0002 and renamed by core.0004.
    return Role.objects.get(code=ADMIN_ROLE_CODE)


@pytest.fixture
def staff_role():
    role = Role.objects.get(code="facilitador")
    permission = Permission.objects.create(
        code="spaces.approve_reservation", name="Aprobar reservas"
    )
    RolePermission.objects.create(role=role, permission=permission)
    return role


@pytest.fixture
def admin(admin_role):
    user = make_user("admin@unicesar.edu.co", "9001", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=admin_role)
    return user


@pytest.fixture
def student():
    return make_user("ana@unicesar.edu.co", "1001", program="Ingeniería de Sistemas")


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


class TestAccessControl:
    def test_anonymous_cannot_manage_roles(self, api_client):
        assert api_client.get(ROLES_URL).status_code == 401

    def test_user_without_permission_is_rejected(self, student):
        response = client_for(student).get(ROLES_URL)
        assert response.status_code == 403
        assert response.json()["detail"] == "No tienes permiso para realizar esta acción."

    def test_superuser_passes_every_check(self):
        superuser = User.objects.create_superuser(
            email="root@unicesar.edu.co",
            password="clave-segura-123",
            institutional_id="1",
            first_name="Root",
            last_name="Admin",
        )
        assert client_for(superuser).get(ROLES_URL).status_code == 200

    def test_view_without_required_permission_fails_loudly(self, rf, admin):
        class Broken(APIView):
            permission_classes = [HasPermissionCode]

        request = rf.get("/")
        request.user = admin
        with pytest.raises(AssertionError):
            HasPermissionCode().has_permission(request, Broken())


class TestCatalog:
    def test_lists_roles_with_their_permissions(self, admin, staff_role):
        response = client_for(admin).get(ROLES_URL)
        assert response.status_code == 200
        roles = {role["code"]: role for role in response.json()["results"]}
        assert roles["facilitador"]["permissions"] == [
            "spaces.approve_reservation",
            "trainings.manage_requests",
        ]
        assert roles[ADMIN_ROLE_CODE]["permissions"] == ADMIN_PERMISSIONS

    def test_lists_permissions(self, admin, staff_role):
        response = client_for(admin).get(PERMISSIONS_URL)
        codes = [p["code"] for p in response.json()["results"]]
        assert codes == sorted([*ADMIN_PERMISSIONS, "spaces.approve_reservation"])


@pytest.fixture
def employee():
    return make_user("empleado@unicesar.edu.co", "1002", user_type=UserType.ADMINISTRATIVE)


class TestAssignRole:
    def test_ca1_assigned_role_permissions_become_effective(self, admin, employee, staff_role):
        assert not employee.has_perm("spaces.approve_reservation")

        response = client_for(admin).post(
            user_roles_url(employee), {"role": staff_role.pk}, format="json"
        )

        assert response.status_code == 201
        assert response.json()["role"] == {
            "id": staff_role.pk,
            "code": "facilitador",
            "name": "Facilitador",
        }
        assert response.json()["assigned_by"] == admin.email
        assert User.objects.get(pk=employee.pk).has_perm("spaces.approve_reservation")
        assert UserRole.objects.get(user=employee, role=staff_role).assigned_by == admin

    def test_role_cannot_be_assigned_twice(self, admin, employee, staff_role):
        UserRole.objects.create(user=employee, role=staff_role)
        response = client_for(admin).post(
            user_roles_url(employee), {"role": staff_role.pk}, format="json"
        )
        assert response.status_code == 400
        assert response.json()["role"] == ["El usuario ya tiene este rol."]

    def test_inactive_role_cannot_be_assigned(self, admin, employee, staff_role):
        staff_role.is_active = False
        staff_role.save()
        response = client_for(admin).post(
            user_roles_url(employee), {"role": staff_role.pk}, format="json"
        )
        assert response.status_code == 400

    def test_admin_role_is_not_assigned_from_the_app(self, admin, employee, admin_role):
        response = client_for(admin).post(
            user_roles_url(employee), {"role": admin_role.pk}, format="json"
        )
        assert response.status_code == 400
        assert response.json()["role"] == [ADMIN_ROLE_LOCKED]
        assert not UserRole.objects.filter(user=employee, role=admin_role).exists()

    def test_unknown_role_is_rejected(self, admin, employee):
        response = client_for(admin).post(user_roles_url(employee), {"role": 999}, format="json")
        assert response.status_code == 400
        assert response.json()["role"] == ["El rol no existe."]

    def test_lists_roles_of_a_user(self, admin, employee, staff_role):
        UserRole.objects.create(user=employee, role=staff_role, assigned_by=admin)
        response = client_for(admin).get(user_roles_url(employee))
        assert response.status_code == 200
        assert [ur["role"]["code"] for ur in response.json()] == ["facilitador"]


class TestRevokeRole:
    def test_ca2_revoked_role_loses_its_permissions(self, admin, employee, staff_role):
        UserRole.objects.create(user=employee, role=staff_role)
        assert User.objects.get(pk=employee.pk).has_perm("spaces.approve_reservation")

        response = client_for(admin).delete(user_role_url(employee, staff_role))

        assert response.status_code == 204
        assert not User.objects.get(pk=employee.pk).has_perm("spaces.approve_reservation")

    def test_revoking_a_role_the_user_does_not_have(self, admin, employee, staff_role):
        response = client_for(admin).delete(user_role_url(employee, staff_role))
        assert response.status_code == 404
        assert response.json()["detail"] == "El usuario no tiene este rol."

    def test_ca4_admin_cannot_remove_own_admin_role(self, admin, admin_role):
        response = client_for(admin).delete(user_role_url(admin, admin_role))
        assert response.status_code == 400
        assert response.json()["role"] == [ADMIN_ROLE_LOCKED]
        assert UserRole.objects.filter(user=admin, role=admin_role).exists()

    def test_admin_role_is_not_removed_from_someone_else_either(self, admin, admin_role):
        other = make_user("otro@unicesar.edu.co", "9002", user_type=UserType.ADMINISTRATIVE)
        UserRole.objects.create(user=other, role=admin_role)
        response = client_for(admin).delete(user_role_url(other, admin_role))
        assert response.status_code == 400
        assert UserRole.objects.filter(user=other, role=admin_role).exists()


def user_url(user):
    return reverse("core:user-detail", kwargs={"user_id": user.pk})


@pytest.mark.parametrize("kind", [UserType.STUDENT, UserType.TEACHER])
def test_academic_roles_are_read_only(admin, staff_role, kind):
    user = make_user("academico@unicesar.edu.co", "12345", user_type=kind)
    client = client_for(admin)
    assert client.post(user_roles_url(user), {"role": staff_role.pk}).status_code == 400
    UserRole.objects.create(user=user, role=staff_role)
    assert client.delete(user_role_url(user, staff_role)).status_code == 400
    assert (
        client.put(reverse("core:staff-role", args=[user.pk]), {"role": "ninguno"}).status_code
        == 400
    )
    assert user.has_role("facilitador")


def test_replace_staff_role(admin, employee):
    url = reverse("core:staff-role", args=[employee.pk])
    client = client_for(admin)
    for code in ("facilitador", "gestor_espacios", "gestor_espacios", "ninguno"):
        response = client.put(url, {"role": code})
        assert response.status_code == 200
        assert response.data["roles"] == ([] if code == "ninguno" else [code])


class TestActivateUser:
    def test_deactivate_and_reactivate(self, admin, student):
        client = client_for(admin)

        response = client.patch(user_url(student), {"is_active": False}, format="json")

        assert response.status_code == 200
        assert response.json()["is_active"] is False
        student.refresh_from_db()
        assert not student.is_active
        assert client.patch(user_url(student), {"is_active": True}, format="json").json()[
            "is_active"
        ]

    def test_the_current_token_stops_working(self, admin, student):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(student)}")
        assert client.get(MY_ACCESS_URL).status_code == 200

        client_for(admin).patch(user_url(student), {"is_active": False}, format="json")

        assert client.get(MY_ACCESS_URL).status_code == 401

    def test_cannot_deactivate_yourself(self, admin):
        response = client_for(admin).patch(user_url(admin), {"is_active": False}, format="json")

        assert response.status_code == 400
        assert response.json()["is_active"] == ["No puedes desactivar tu propia cuenta."]
        admin.refresh_from_db()
        assert admin.is_active

    def test_superuser_is_changed_only_in_the_django_admin(self, admin):
        root = User.objects.create_superuser(
            email="root@unicesar.edu.co",
            password="clave-segura-123",
            institutional_id="1",
            first_name="Root",
            last_name="Admin",
        )

        response = client_for(admin).patch(user_url(root), {"is_active": False}, format="json")

        assert response.status_code == 400
        root.refresh_from_db()
        assert root.is_active

    @pytest.mark.parametrize("body", [{}, {"is_active": None}, {"is_active": "quizá"}])
    def test_is_active_is_required_and_boolean(self, admin, student, body):
        response = client_for(admin).patch(user_url(student), body, format="json")

        assert response.status_code == 400
        assert "is_active" in response.json()

    def test_other_fields_are_ignored(self, admin, student):
        client_for(admin).patch(
            user_url(student), {"is_active": True, "email": "otro@unicesar.edu.co"}, format="json"
        )

        student.refresh_from_db()
        assert student.email == "ana@unicesar.edu.co"

    def test_unknown_user_is_404(self, admin):
        url = reverse("core:user-detail", kwargs={"user_id": uuid.uuid4()})
        assert client_for(admin).patch(url, {"is_active": False}, format="json").status_code == 404

    def test_user_without_permission_is_403(self, student, admin):
        response = client_for(student).patch(user_url(admin), {"is_active": False}, format="json")

        assert response.status_code == 403


class TestFindUser:
    def test_search_by_email_or_institutional_id(self, admin, student):
        response = client_for(admin).get(USERS_URL, {"search": "1001"})
        results = response.json()["results"]
        assert [u["email"] for u in results] == ["ana@unicesar.edu.co"]

    def test_ca3_search_without_matches_returns_empty_list(self, admin):
        response = client_for(admin).get(USERS_URL, {"search": "no-existe"})
        assert response.status_code == 200
        assert response.json()["count"] == 0

    def test_ca3_unknown_user_returns_404(self, admin, staff_role):
        url = reverse("core:user-role-list", kwargs={"user_id": uuid.uuid4()})
        response = client_for(admin).post(url, {"role": staff_role.pk}, format="json")
        assert response.status_code == 404
        assert response.json()["detail"] == "El usuario no existe."

    def test_filter_by_role_code(self, admin, student, staff_role):
        UserRole.objects.create(user=student, role=staff_role)
        make_user("otra@unicesar.edu.co", "1002")
        client = client_for(admin)

        facilitators = client.get(USERS_URL, {"role": FACILITATOR_ROLE_CODE}).json()["results"]
        admins = client.get(USERS_URL, {"role": ADMIN_ROLE_CODE, "search": "ana@"}).json()

        assert [u["email"] for u in facilitators] == ["ana@unicesar.edu.co"]
        assert admins["count"] == 0

    def test_search_shows_the_roles_of_each_user(self, admin, student, staff_role):
        UserRole.objects.create(user=student, role=staff_role)
        response = client_for(admin).get(USERS_URL, {"search": "ana@"})
        assert response.json()["results"][0]["roles"] == ["facilitador"]


class TestMyAccess:
    def test_returns_my_roles_and_permissions(self, admin):
        response = client_for(admin).get(MY_ACCESS_URL)
        assert response.status_code == 200
        assert response.json() == {
            "roles": [ADMIN_ROLE_CODE],
            "permissions": ADMIN_PERMISSIONS,
            "extra_permissions": [],
            "is_superuser": False,
        }

    def test_requires_login(self, api_client):
        assert api_client.get(MY_ACCESS_URL).status_code == 401


def test_migrations_leave_the_three_staff_roles():
    roles = {role.code: role for role in Role.objects.prefetch_related("role_permissions")}

    def codes(code):
        return set(roles[code].role_permissions.values_list("permission__code", flat=True))

    assert set(roles) == {ADMIN_ROLE_CODE, FACILITATOR_ROLE_CODE, SPACES_MANAGER_ROLE_CODE}
    assert roles[ADMIN_ROLE_CODE].name == "Administración de la biblioteca"
    assert codes(ADMIN_ROLE_CODE) == set(ADMIN_PERMISSIONS)
    assert codes(FACILITATOR_ROLE_CODE) == {"trainings.manage_requests"}
    assert codes(SPACES_MANAGER_ROLE_CODE) == {MANAGE_SPACES, MANAGE_RESERVATIONS}


def test_spaces_manager_role_grants_the_spaces_permissions():
    user = make_user("staff@unicesar.edu.co", "5005", user_type=UserType.ADMINISTRATIVE)
    assert not user.has_perm(MANAGE_RESERVATIONS)

    UserRole.objects.create(user=user, role=Role.objects.get(code=SPACES_MANAGER_ROLE_CODE))

    user = User.objects.get(pk=user.pk)
    assert user.has_perm(MANAGE_RESERVATIONS) and user.has_perm(MANAGE_SPACES)
    assert not user.has_perm(MANAGE_LOANS)
