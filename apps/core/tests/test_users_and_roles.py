import uuid

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from apps.core.models import Permission, Role, RolePermission, UserRole, UserType

pytestmark = pytest.mark.django_db

User = get_user_model()


def make_user(email="ana@unicesar.edu.co", institutional_id="1001", **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def make_superuser(email="admin@unicesar.edu.co", institutional_id="9999"):
    return User.objects.create_superuser(
        email=email,
        password="clave-segura-123",
        institutional_id=institutional_id,
        first_name="Admin",
        last_name="Biblioteca",
    )


def fresh(user):
    """Reload the user so the role-permission cache starts empty."""
    return User.objects.get(pk=user.pk)


def test_user_id_is_uuid():
    user = make_user()
    assert isinstance(user.pk, uuid.UUID)


def test_institutional_user_has_no_usable_password():
    user = make_user(email="Ana@UNICESAR.edu.co", program="Ingeniería de Sistemas", semester="6")
    assert user.email == "ana@unicesar.edu.co"
    assert not user.has_usable_password()
    assert user.is_active and not user.is_staff and not user.is_superuser
    assert user.program == "Ingeniería de Sistemas"
    assert user.department == ""
    assert user.created_at is not None


def test_email_and_institutional_id_are_unique():
    make_user()
    with pytest.raises(IntegrityError), transaction.atomic():
        make_user(institutional_id="2002")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_user(email="otra@unicesar.edu.co")


def test_create_superuser_for_django_admin():
    admin = make_superuser()
    assert admin.is_staff and admin.is_superuser
    assert admin.user_type == UserType.ADMINISTRATIVE
    assert admin.check_password("clave-segura-123")


def test_permissions_come_from_active_roles():
    user = make_user()
    staff = Role.objects.create(name="Personal autorizado")
    approve = Permission.objects.create(code="spaces.approve_reservation", name="Aprobar reservas")
    RolePermission.objects.create(role=staff, permission=approve)

    assert not fresh(user).has_perm("spaces.approve_reservation")

    UserRole.objects.create(user=user, role=staff)
    user = fresh(user)
    assert user.has_role("Personal autorizado")
    assert user.has_perm("spaces.approve_reservation")
    assert user.has_module_perms("spaces")
    assert not user.has_module_perms("tablets")

    staff.is_active = False
    staff.save()
    assert not fresh(user).has_perm("spaces.approve_reservation")


def test_inactive_user_gets_no_role_permissions():
    user = make_user(is_active=False)
    role = Role.objects.create(name="Administrador")
    perm = Permission.objects.create(code="portal.change_content", name="Editar contenidos")
    RolePermission.objects.create(role=role, permission=perm)
    UserRole.objects.create(user=user, role=role)
    assert not fresh(user).has_perm("portal.change_content")


def test_superuser_keeps_every_permission():
    assert make_superuser().has_perm("cualquier.permiso")


def test_role_cannot_be_assigned_twice():
    user = make_user()
    role = Role.objects.create(name="Facilitador")
    UserRole.objects.create(user=user, role=role)
    with pytest.raises(IntegrityError), transaction.atomic():
        UserRole.objects.create(user=user, role=role)


def test_permission_cannot_be_added_twice_to_a_role():
    role = Role.objects.create(name="Responsable de préstamos")
    perm = Permission.objects.create(code="tablets.change_tabletloan", name="Gestionar préstamos")
    RolePermission.objects.create(role=role, permission=perm)
    with pytest.raises(IntegrityError), transaction.atomic():
        RolePermission.objects.create(role=role, permission=perm)


def test_role_in_use_cannot_be_deleted():
    user = make_user()
    role = Role.objects.create(name="Usuario")
    UserRole.objects.create(user=user, role=role)
    with pytest.raises(ProtectedError):
        role.delete()


def test_assigned_by_keeps_who_assigned_the_role():
    admin = make_user(email="admin@unicesar.edu.co", institutional_id="9")
    user = make_user()
    role = Role.objects.create(name="Usuario")
    assignment = UserRole.objects.create(user=user, role=role, assigned_by=admin)
    assert assignment.assigned_by == admin
    assert admin.assigned_user_roles.count() == 1


def test_initial_roles_fixture_loads():
    from django.core.management import call_command

    call_command("loaddata", "initial_roles", verbosity=0)
    names = set(Role.objects.values_list("name", flat=True))
    assert {"Administrador", "Facilitador", "Usuario"} <= names
