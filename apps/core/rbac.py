"""Role-based access control (RF-07 / HU-07).

Business rules for assigning and removing roles. Views call these functions so
the rules hold no matter which endpoint (or the admin) triggers the change.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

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

STAFF_ROLE_ONLY = (
    "Solo docentes y administrativos con la cuenta aprobada pueden tener roles del personal."
)
PENDING_ACCOUNT_MESSAGE = (
    "La cuenta espera la aprobación de la biblioteca: apruébala en la bandeja de solicitudes."
)
NOT_PENDING_MESSAGE = "La cuenta ya no está pendiente de aprobación."

ADMIN_ROLE_LOCKED = (
    "El rol de administración de la biblioteca no se asigna ni se retira desde la app: "
    "se nombra con el comando set_library_admin."
)


def assign_role(*, user: User, role: Role, assigned_by: User | None) -> UserRole:
    """Give `role` to `user` (HU-07, CA1). The administrator role is never given here."""
    if role.code == ADMIN_ROLE_CODE:
        raise ValidationError({"role": [ADMIN_ROLE_LOCKED]})
    if user.user_type == UserType.STUDENT or user.approved_at is None:
        raise ValidationError({"role": [STAFF_ROLE_ONLY]})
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
    deleted, _ = UserRole.objects.filter(user=user, role=role).delete()
    if not deleted:
        raise NotFound("El usuario no tiene este rol.")


@transaction.atomic
def set_extra_permissions(*, user: User, codes: list[str], granted_by: User) -> list[str]:
    """Replace the person's extra permissions with `codes` (all of EXTRA_PERMISSIONS)."""
    if codes and not user.user_roles.filter(role__is_active=True).exists():
        raise ValidationError({"permissions": [NO_ROLE_MESSAGE]})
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
    if user.pk == changed_by.pk:
        raise ValidationError({"is_active": ["No puedes desactivar tu propia cuenta."]})
    if user.is_superuser:
        raise ValidationError(
            {"is_active": ["Un superusuario solo se puede cambiar desde el admin de Django."]}
        )
    if user.approved_at is None:
        raise ValidationError({"is_active": [PENDING_ACCOUNT_MESSAGE]})
    if user.is_active != is_active:
        user.is_active = is_active
        user.save(update_fields=["is_active", "updated_at"])
    return user


class AlreadyDecided(APIException):
    status_code = 409
    default_detail = NOT_PENDING_MESSAGE
    default_code = "not_pending"


def pending_users():
    """Account requests waiting for the library, oldest first."""
    return User.objects.filter(approved_at__isnull=True).order_by("created_at", "pk")


@transaction.atomic
def approve_user(*, user_id, approved_by: User) -> User:
    """Let a pending teacher or administrative account log in. It gets no role.

    The row is locked, so two approvals at once activate it only once, and an account
    suspended after its approval stays suspended if an old approval is retried.
    """
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        raise NotFound("El usuario no existe.")
    if user.approved_at is not None:
        raise AlreadyDecided()
    user.is_active = True
    user.approved_at = timezone.now()
    user.approved_by = approved_by
    user.save(update_fields=["is_active", "approved_at", "approved_by", "updated_at"])
    return user


@transaction.atomic
def delete_pending_user(*, user_id) -> None:
    """Discard an account request the library does not approve, so the person can ask again.

    Only pending accounts: an approved one is suspended, never deleted from the app.
    """
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        raise NotFound("El usuario no existe.")
    if user.approved_at is not None:
        raise AlreadyDecided()
    user.delete()
