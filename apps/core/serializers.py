import re

from rest_framework import serializers

from .models import Permission, RequestStatus, RequestType, Role, User, UserRole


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
        fields = ["id", "code", "name", "description", "is_active", "permissions"]

    def get_permissions(self, role) -> list[str]:
        return sorted(rp.permission.code for rp in role.role_permissions.all())


class RoleBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "code", "name"]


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
    roles = serializers.SerializerMethodField(help_text="Códigos de los roles del usuario.")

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
        return sorted(ur.role.code for ur in user.user_roles.all())


class UserActiveSerializer(serializers.Serializer):
    """Body of PATCH /api/v1/users/<id>/: only the account status can change."""

    is_active = serializers.BooleanField(
        help_text="false desactiva la cuenta (no puede iniciar sesión); true la reactiva.",
        error_messages={
            "required": "Envía `is_active` con true o false.",
            "invalid": "`is_active` debe ser true o false.",
            "null": "`is_active` debe ser true o false.",
        },
    )


class AssignRoleSerializer(serializers.Serializer):
    role = serializers.PrimaryKeyRelatedField(
        queryset=Role.objects.all(),
        error_messages={"does_not_exist": "El rol no existe."},
        help_text="id del rol que se asigna.",
    )


class MyAccessSerializer(serializers.Serializer):
    """What the logged-in user can do. The frontend uses it to show or hide options."""

    roles = serializers.ListField(
        child=serializers.CharField(), help_text="Códigos de los roles activos."
    )
    permissions = serializers.ListField(child=serializers.CharField())
    is_superuser = serializers.BooleanField()


# --- User profile (RF-06 / HU-06) ---------------------------------------------------

# Colombian mobile: 10 digits starting with 3, once spaces, hyphens and +57 are removed.
MOBILE_PATTERN = re.compile(r"^3\d{9}$")
PHONE_MESSAGE = (
    "El celular debe tener 10 dígitos y empezar por 3, p. ej. 300 123 4567 o +57 3001234567."
)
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
                "help_text": (
                    "Celular de 10 dígitos que empieza por 3; se aceptan espacios, guiones y "
                    "el prefijo +57. Se guardan solo los 10 dígitos."
                ),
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
        """Store the 10 digits only, so every phone is saved the same way."""
        if not value:
            return value
        digits = re.sub(r"[\s\-]", "", value).removeprefix("+57")
        if not MOBILE_PATTERN.match(digits):
            raise serializers.ValidationError(PHONE_MESSAGE)
        return digits

    def validate_semester(self, value: str) -> str:
        if value and not SEMESTER_PATTERN.match(value):
            raise serializers.ValidationError(
                "El semestre debe ser un número (p. ej. 5) o un periodo académico (p. ej. 2026-1)."
            )
        return value


# --- «Mis solicitudes» (HU-08) -----------------------------------------------------------


class HistoryEntrySerializer(serializers.Serializer):
    previous_status = serializers.CharField()
    new_status = serializers.CharField()
    new_status_display = serializers.CharField(source="get_new_status_display")
    reason = serializers.CharField()
    changed_by = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField()

    def get_changed_by(self, entry) -> str | None:
        return entry.changed_by.get_full_name() if entry.changed_by else None


class ActivitySerializer(HistoryEntrySerializer):
    """A status change of one of the user's requests («Mi actividad»)."""

    request_id = serializers.IntegerField()
    service = serializers.CharField(source="request.request_type")
    service_label = serializers.CharField(source="request.get_request_type_display")


class MyRequestQuerySerializer(serializers.Serializer):
    """Query string of GET /api/v1/me/requests/."""

    status = serializers.ChoiceField(
        choices=RequestStatus.choices,
        required=False,
        error_messages={
            "invalid_choice": "Estado no válido. Usa: " + ", ".join(RequestStatus.values) + "."
        },
    )
    service = serializers.ChoiceField(
        choices=RequestType.choices,
        required=False,
        error_messages={
            "invalid_choice": "Servicio no válido. Usa: " + ", ".join(RequestType.values) + "."
        },
    )


class RequestSummarySerializer(serializers.Serializer):
    """One request in «Mis solicitudes», whatever its service (RequestSummary)."""

    id = serializers.IntegerField()
    service = serializers.ChoiceField(choices=RequestType.choices)
    service_label = serializers.CharField()
    title = serializers.CharField()
    status = serializers.ChoiceField(choices=RequestStatus.choices)
    status_label = serializers.CharField(help_text="Estado en español, p. ej. «Pendiente».")
    created_at = serializers.DateTimeField()
    scheduled_for = serializers.DateTimeField(
        allow_null=True, help_text="Cuándo es el servicio; null si no aplica."
    )


class MyRequestDetailSerializer(RequestSummarySerializer):
    details = serializers.DictField(help_text="Datos propios del servicio solicitado.")
    closed_at = serializers.DateTimeField(allow_null=True)
    history = HistoryEntrySerializer(many=True)
