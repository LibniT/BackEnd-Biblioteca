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
from apps.core.rbac import ADMIN_ROLE_NAME, MANAGE_ROLES
from apps.portal.views import MANAGE_CONTENT, MANAGE_RESOURCES
from apps.spaces.views import MANAGE_RESERVATIONS, MANAGE_SPACES
from apps.system_config.views import MANAGE_PARAMETERS
from apps.tablets.views import MANAGE_LOANS

pytestmark = pytest.mark.django_db

ROLES_URL = reverse("core:role-list")
PERMISSIONS_URL = reverse("core:permission-list")
USERS_URL = reverse("core:user-search")
MY_ACCESS_URL = reverse("core:my-access")

# Every permission the migrations give to the Administrador role, sorted by code.
# Add here the permission of each new module (core.0002, portal.0003 and 0004,
# system_config.0002, spaces.0002 and 0003, advisories.0003, tablets.0002, statistics.0003,
# trainings.0002 and 0004).
ADMIN_PERMISSIONS = sorted(
    [
        MANAGE_ROLES,
        MANAGE_CONTENT,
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
SPACES_STAFF_ROLE_NAME = "Personal de espacios"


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
    # Seeded by migration core.0002 together with its permission.
    return Role.objects.get(name=ADMIN_ROLE_NAME)


@pytest.fixture
def staff_role():
    role = Role.objects.get(name="Personal autorizado")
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
        roles = {role["name"]: role for role in response.json()["results"]}
        assert roles["Personal autorizado"]["permissions"] == [
            "spaces.approve_reservation",
            "trainings.manage_requests",
        ]
        assert roles[ADMIN_ROLE_NAME]["permissions"] == ADMIN_PERMISSIONS

    def test_lists_permissions(self, admin, staff_role):
        response = client_for(admin).get(PERMISSIONS_URL)
        codes = [p["code"] for p in response.json()["results"]]
        assert codes == sorted([*ADMIN_PERMISSIONS, "spaces.approve_reservation"])


class TestAssignRole:
    def test_ca1_assigned_role_permissions_become_effective(self, admin, student, staff_role):
        assert not student.has_perm("spaces.approve_reservation")

        response = client_for(admin).post(
            user_roles_url(student), {"role": staff_role.pk}, format="json"
        )

        assert response.status_code == 201
        assert response.json()["role"] == {"id": staff_role.pk, "name": "Personal autorizado"}
        assert response.json()["assigned_by"] == admin.email
        assert User.objects.get(pk=student.pk).has_perm("spaces.approve_reservation")
        assert UserRole.objects.get(user=student, role=staff_role).assigned_by == admin

    def test_role_cannot_be_assigned_twice(self, admin, student, staff_role):
        UserRole.objects.create(user=student, role=staff_role)
        response = client_for(admin).post(
            user_roles_url(student), {"role": staff_role.pk}, format="json"
        )
        assert response.status_code == 400
        assert response.json()["role"] == ["El usuario ya tiene este rol."]

    def test_inactive_role_cannot_be_assigned(self, admin, student, staff_role):
        staff_role.is_active = False
        staff_role.save()
        response = client_for(admin).post(
            user_roles_url(student), {"role": staff_role.pk}, format="json"
        )
        assert response.status_code == 400

    def test_unknown_role_is_rejected(self, admin, student):
        response = client_for(admin).post(user_roles_url(student), {"role": 999}, format="json")
        assert response.status_code == 400
        assert response.json()["role"] == ["El rol no existe."]

    def test_lists_roles_of_a_user(self, admin, student, staff_role):
        UserRole.objects.create(user=student, role=staff_role, assigned_by=admin)
        response = client_for(admin).get(user_roles_url(student))
        assert response.status_code == 200
        assert [ur["role"]["name"] for ur in response.json()] == ["Personal autorizado"]


class TestRevokeRole:
    def test_ca2_revoked_role_loses_its_permissions(self, admin, student, staff_role):
        UserRole.objects.create(user=student, role=staff_role)
        assert User.objects.get(pk=student.pk).has_perm("spaces.approve_reservation")

        response = client_for(admin).delete(user_role_url(student, staff_role))

        assert response.status_code == 204
        assert not User.objects.get(pk=student.pk).has_perm("spaces.approve_reservation")

    def test_revoking_a_role_the_user_does_not_have(self, admin, student, staff_role):
        response = client_for(admin).delete(user_role_url(student, staff_role))
        assert response.status_code == 404
        assert response.json()["detail"] == "El usuario no tiene este rol."

    def test_ca4_admin_cannot_remove_own_admin_role(self, admin, admin_role):
        response = client_for(admin).delete(user_role_url(admin, admin_role))
        assert response.status_code == 400
        assert response.json()["role"] == ["No puedes retirarte tu propio rol de Administrador."]
        assert UserRole.objects.filter(user=admin, role=admin_role).exists()

    def test_admin_can_remove_admin_role_from_someone_else(self, admin, admin_role):
        other = make_user("otro@unicesar.edu.co", "9002", user_type=UserType.ADMINISTRATIVE)
        UserRole.objects.create(user=other, role=admin_role)
        response = client_for(admin).delete(user_role_url(other, admin_role))
        assert response.status_code == 204


def user_url(user):
    return reverse("core:user-detail", kwargs={"user_id": user.pk})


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

    def test_search_shows_the_roles_of_each_user(self, admin, student, staff_role):
        UserRole.objects.create(user=student, role=staff_role)
        response = client_for(admin).get(USERS_URL, {"search": "ana@"})
        assert response.json()["results"][0]["roles"] == ["Personal autorizado"]


class TestMyAccess:
    def test_returns_my_roles_and_permissions(self, admin):
        response = client_for(admin).get(MY_ACCESS_URL)
        assert response.status_code == 200
        assert response.json() == {
            "roles": [ADMIN_ROLE_NAME],
            "permissions": ADMIN_PERMISSIONS,
            "is_superuser": False,
        }

    def test_requires_login(self, api_client):
        assert api_client.get(MY_ACCESS_URL).status_code == 401


def test_migration_seeds_the_roles_and_the_admin_permission():
    names = set(Role.objects.values_list("name", flat=True))
    assert {
        ADMIN_ROLE_NAME,
        "Personal autorizado",
        "Facilitador",
        "Responsable de préstamos",
        "Usuario",
    } <= names
    admin_role = Role.objects.get(name=ADMIN_ROLE_NAME)
    codes = set(admin_role.role_permissions.values_list("permission__code", flat=True))
    assert codes == set(ADMIN_PERMISSIONS)


def test_migration_seeds_the_spaces_staff_role_with_reservations_permission():
    # Seeded by migration spaces.0002 (base of HU-19 / HU-20).
    permission = Permission.objects.get(code=MANAGE_RESERVATIONS)
    assert permission.name == "Gestionar reservas de espacios"
    spaces_staff = Role.objects.get(name=SPACES_STAFF_ROLE_NAME)
    assert spaces_staff.is_active
    codes = set(spaces_staff.role_permissions.values_list("permission__code", flat=True))
    assert codes == {MANAGE_RESERVATIONS}
    assert RolePermission.objects.filter(role__name=ADMIN_ROLE_NAME, permission=permission).exists()


def test_spaces_staff_role_grants_manage_reservations():
    user = make_user("staff@unicesar.edu.co", "5005", user_type=UserType.ADMINISTRATIVE)
    assert not user.has_perm(MANAGE_RESERVATIONS)

    UserRole.objects.create(user=user, role=Role.objects.get(name=SPACES_STAFF_ROLE_NAME))

    assert User.objects.get(pk=user.pk).has_perm(MANAGE_RESERVATIONS)


def test_migration_gives_the_loans_permission_to_the_loans_role():
    role = Role.objects.get(name="Responsable de préstamos")
    codes = set(role.role_permissions.values_list("permission__code", flat=True))
    assert codes == {MANAGE_LOANS}
