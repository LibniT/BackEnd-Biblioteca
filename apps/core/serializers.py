from rest_framework import serializers

from .models import Permission, Role, User, UserRole


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ["id", "code", "name", "description"]


class RoleSerializer(serializers.ModelSerializer):
    permissions = serializers.SerializerMethodField(
        help_text="Códigos de los permisos que otorga el rol."
    )

    class Meta:
        model = Role
        fields = ["id", "name", "description", "is_active", "permissions"]

    def get_permissions(self, role) -> list[str]:
        return sorted(rp.permission.code for rp in role.role_permissions.all())


class RoleBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "name"]


class UserRoleSerializer(serializers.ModelSerializer):
    role = RoleBriefSerializer(read_only=True)
    assigned_by = serializers.SerializerMethodField(
        help_text="Correo de quien asignó el rol; null si lo asignó el sistema."
    )

    class Meta:
        model = UserRole
        fields = ["role", "assigned_by", "assigned_at"]

    def get_assigned_by(self, user_role) -> str | None:
        return user_role.assigned_by.email if user_role.assigned_by else None


class UserWithRolesSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField(help_text="Nombres de los roles del usuario.")

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "institutional_id",
            "user_type",
            "is_active",
            "roles",
        ]

    def get_roles(self, user) -> list[str]:
        return sorted(ur.role.name for ur in user.user_roles.all())


class AssignRoleSerializer(serializers.Serializer):
    role = serializers.PrimaryKeyRelatedField(
        queryset=Role.objects.all(),
        error_messages={"does_not_exist": "El rol no existe."},
        help_text="id del rol que se asigna.",
    )


class MyAccessSerializer(serializers.Serializer):
    """What the logged-in user can do. The frontend uses it to show or hide options."""

    roles = serializers.ListField(child=serializers.CharField())
    permissions = serializers.ListField(child=serializers.CharField())
    is_superuser = serializers.BooleanField()
