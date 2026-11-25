"""DRF permission classes based on the system's own roles (RF-07 / HU-07)."""

from rest_framework.permissions import SAFE_METHODS, BasePermission


class HasPermissionCode(BasePermission):
    """Allow the request only if the user has the view's `required_permission`.

    Usage in any module:

        class SpaceAdminView(APIView):
            permission_classes = [HasPermissionCode]
            required_permission = "spaces.change_space"

    The code is checked with `user.has_perm()`, which looks at the permissions of
    the user's active roles (superusers pass every check).
    """

    message = "No tienes permiso para realizar esta acción."

    def has_permission(self, request, view) -> bool:
        code = getattr(view, "required_permission", None)
        if not code:
            raise AssertionError(
                f"{view.__class__.__name__} usa HasPermissionCode sin definir required_permission."
            )
        user = request.user
        return bool(user and user.is_authenticated and user.has_perm(code))


class CanLookUpPeople(BasePermission):
    """Staff who act on someone's behalf: see rbac.PEOPLE_LOOKUP_PERMISSIONS."""

    message = "No tienes permiso para realizar esta acción."

    def has_permission(self, request, view) -> bool:
        from . import rbac

        user = request.user
        if not (user and user.is_authenticated):
            return False
        return any(user.has_perm(code) for code in rbac.PEOPLE_LOOKUP_PERMISSIONS) or (
            rbac.FACILITATOR_ROLE_CODE in user.get_role_codes()
        )


class PublicReadOrHasPermissionCode(HasPermissionCode):
    """Anyone can read (GET, HEAD, OPTIONS); writing needs the view's `required_permission`.

    For catalogs the whole community consults but only the administration edits,
    such as holidays or the library's opening hours (RF-28 / HU-28).
    """

    def has_permission(self, request, view) -> bool:
        if request.method in SAFE_METHODS:
            return True
        return super().has_permission(request, view)
