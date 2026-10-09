"""Role-based access control (RF-07 / HU-07).

Business rules for assigning and removing roles. Views call these functions so
the rules hold no matter which endpoint (or the admin) triggers the change.
"""

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, ValidationError

from .models import Role, User, UserRole

ADMIN_ROLE_NAME = "Administrador"

# Permission codes used by this module (they live in core_permission).
MANAGE_ROLES = "core.manage_roles"


def assign_role(*, user: User, role: Role, assigned_by: User | None) -> UserRole:
    """Give `role` to `user` (HU-07, CA1)."""
    if not role.is_active:
        raise ValidationError({"role": ["El rol está inactivo y no se puede asignar."]})
    try:
        with transaction.atomic():
            return UserRole.objects.create(user=user, role=role, assigned_by=assigned_by)
    except IntegrityError as exc:
        raise ValidationError({"role": ["El usuario ya tiene este rol."]}) from exc


def revoke_role(*, user: User, role: Role, revoked_by: User | None) -> None:
    """Take `role` away from `user` (HU-07, CA2).

    An administrator cannot remove their own Administrador role (HU-07, CA4),
    so the system never ends up without anyone able to manage roles by mistake.
    """
    if revoked_by is not None and user.pk == revoked_by.pk and role.name == ADMIN_ROLE_NAME:
        raise ValidationError({"role": ["No puedes retirarte tu propio rol de Administrador."]})
    deleted, _ = UserRole.objects.filter(user=user, role=role).delete()
    if not deleted:
        raise NotFound("El usuario no tiene este rol.")
