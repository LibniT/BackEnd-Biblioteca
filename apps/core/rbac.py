"""Role-based access control (RF-07 / HU-07).

Business rules for assigning and removing roles. Views call these functions so
the rules hold no matter which endpoint (or the admin) triggers the change.
"""

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, ValidationError

from .models import Permission, Role, User, UserPermission, UserRole, UserType

# Codes of the three staff roles (core.0004). The community has no role.
ADMIN_ROLE_CODE = "administrador"
FACILITATOR_ROLE_CODE = "facilitador"
SPACES_MANAGER_ROLE_CODE = "gestor_espacios"

# Permission codes used by this module (they live in core_permission).
MANAGE_ROLES = "core.manage_roles"

# The permissions that can be given to one person besides their roles (#256, #296):
# notices and news, the photos of the home screen and the general parameters.
EXTRA_PERMISSIONS = (
    "portal.manage_content",
    "portal.manage_home_photos",
    "system_config.manage_parameters",
)
# Who may look people up to act on their behalf (reserve for them, mark their attendance)
# without seeing roles: those who manage reservations, advisories or trainings, and the
# facilitators, who take attendance at their own sessions.
PEOPLE_LOOKUP_PERMISSIONS = (
    "spaces.manage_reservations",
    "advisories.manage_advisories",
    "trainings.manage_requests",
)
NO_ROLE_MESSAGE = "Los permisos adicionales solo se dan a quien tiene al menos un rol."

ADMIN_ROLE_LOCKED = (
    "El rol de administración de la biblioteca no se asigna ni se retira desde la app: "
    "se nombra con el comando set_library_admin."
)


def require_administrative_account(user):
    if (
        user.user_type != UserType.ADMINISTRATIVE
        or user.pending_approval
        or user.is_superuser
        or user.user_roles.filter(role__code=ADMIN_ROLE_CODE).exists()
    ):
        raise ValidationError("Solo puedes gestionar roles de cuentas administrativas validadas.")


def assign_role(*, user: User, role: Role, assigned_by: User | None) -> UserRole:
    """Give `role` to `user` (HU-07, CA1). The administrator role is never given here."""
    if role.code == ADMIN_ROLE_CODE:
        raise ValidationError({"role": [ADMIN_ROLE_LOCKED]})
    require_administrative_account(user)
    if role.code not in (FACILITATOR_ROLE_CODE, SPACES_MANAGER_ROLE_CODE):
        raise ValidationError("Rol no asignable.")
    if not role.is_active:
        raise ValidationError({"role": ["El rol está inactivo y no se puede asignar."]})
    try:
        with transaction.atomic():
            return UserRole.objects.create(user=user, role=role, assigned_by=assigned_by)
    except IntegrityError as exc:
        raise ValidationError({"role": ["El usuario ya tiene este rol."]}) from exc


def revoke_role(*, user: User, role: Role, revoked_by: User | None) -> None:
    """Take `role` away from `user` (HU-07, CA2).

    The administrator role is never removed here, not even from oneself (HU-07, CA4), so the
    system never ends up without anyone able to manage roles by mistake.
    """
    if role.code == ADMIN_ROLE_CODE:
        raise ValidationError({"role": [ADMIN_ROLE_LOCKED]})
    require_administrative_account(user)
    deleted, _ = UserRole.objects.filter(user=user, role=role).delete()
    if not deleted:
        raise NotFound("El usuario no tiene este rol.")


@transaction.atomic
def set_extra_permissions(*, user: User, codes: list[str], granted_by: User) -> list[str]:
    """Replace the person's extra permissions with `codes` (all of EXTRA_PERMISSIONS)."""
    if codes and not user.user_roles.filter(role__is_active=True).exists():
        raise ValidationError({"permissions": [NO_ROLE_MESSAGE]})
    require_administrative_account(user)
    permissions = Permission.objects.filter(code__in=codes)
    UserPermission.objects.filter(user=user).exclude(permission__in=permissions).delete()
    for permission in permissions:
        UserPermission.objects.get_or_create(
            user=user, permission=permission, defaults={"granted_by": granted_by}
        )
    return extra_permission_codes(user)


def extra_permission_codes(user: User) -> list[str]:
    return sorted(user.extra_permissions.values_list("permission__code", flat=True))


def set_user_active(*, user: User, is_active: bool, changed_by: User) -> User:
    """Activate or deactivate an account (HU-07).

    A deactivated user cannot log in or refresh a token, and their current access token
    stops working too. Nobody can deactivate themselves (same reason as CA4), and a
    superuser is only changed from the Django admin.
    """
    if user.pending_approval:
        raise ValidationError("Valida la solicitud desde la bandeja de cuentas nuevas.")
    if user.pk == changed_by.pk:
        raise ValidationError({"is_active": ["No puedes desactivar tu propia cuenta."]})
    if user.is_superuser:
        raise ValidationError(
            {"is_active": ["Un superusuario solo se puede cambiar desde el admin de Django."]}
        )
    if user.is_active != is_active:
        user.is_active = is_active
        user.save(update_fields=["is_active", "updated_at"])
    return user
