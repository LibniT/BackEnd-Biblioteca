import re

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


# --- User profile (RF-06 / HU-06) ---------------------------------------------------

PHONE_PATTERN = re.compile(r"^[\d\s+\-()]*\d[\d\s+\-()]*$")
# A semester number (e.g. "5") or an academic period (e.g. "2026-1").
SEMESTER_PATTERN = re.compile(r"^(\d{1,2}|\d{4}-[12])$")


class ProfileSerializer(serializers.ModelSerializer):
    """Profile of the logged-in user (HU-06, CA1).

    Institutional data comes from the University (HU-05) and is read only; the
    complementary fields (phone, program, department, semester) are edited with
    ProfileUpdateSerializer.
    """

    user_type_display = serializers.CharField(source="get_user_type_display", read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "institutional_id",
            "email",
            "first_name",
            "last_name",
            "user_type",
            "user_type_display",
            "program",
            "department",
            "semester",
            "phone",
            "is_active",
        ]
        read_only_fields = [
            "id",
            "institutional_id",
            "email",
            "first_name",
            "last_name",
            "user_type",
            "is_active",
        ]


def _text_field_messages(label: str) -> dict:
    return {
        "invalid": f"{label} debe ser un texto.",
        "null": f"{label} no puede ser nulo; envía un texto vacío para borrarlo.",
        "max_length": f"{label} no puede superar {{max_length}} caracteres.",
    }


class ProfileUpdateSerializer(serializers.ModelSerializer):
    """Complementary fields the user can fill in or change (HU-06, CA3 and CA4).

    Only these four fields are writable. Institutional fields (email,
    institutional_id, first_name, last_name, user_type, ...) are not part of this
    serializer, so if the client sends them they are ignored and keep their value
    (HU-06, CA2). Every field is optional and can be cleared with an empty text.
    """

    class Meta:
        model = User
        fields = ["phone", "program", "department", "semester"]
        extra_kwargs = {
            "phone": {
                "help_text": "Dígitos, espacios, +, - y paréntesis. Máximo 20 caracteres.",
                "error_messages": _text_field_messages("El teléfono"),
            },
            "program": {"error_messages": _text_field_messages("El programa académico")},
            "department": {"error_messages": _text_field_messages("La dependencia")},
            "semester": {
                "help_text": "Número de semestre (p. ej. 5) o periodo académico (p. ej. 2026-1).",
                "error_messages": _text_field_messages("El semestre"),
            },
        }

    def validate_phone(self, value: str) -> str:
        if value and not PHONE_PATTERN.match(value):
            raise serializers.ValidationError(
                "El teléfono solo puede contener dígitos, espacios, +, - y paréntesis."
            )
        return value

    def validate_semester(self, value: str) -> str:
        if value and not SEMESTER_PATTERN.match(value):
            raise serializers.ValidationError(
                "El semestre debe ser un número (p. ej. 5) o un periodo académico (p. ej. 2026-1)."
            )
        return value
