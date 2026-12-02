import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from .models import (
    REJECT_CATEGORIES,
    STAFF_CANCEL_CATEGORIES,
    TABLET_CANCEL_CATEGORIES,
    Permission,
    ReasonCategory,
    RequestStatus,
    RequestType,
    Role,
    User,
    UserRole,
    UserType,
)
from .rbac import EXTRA_PERMISSIONS
from .services import accept_privacy_policy, privacy_policy_version
from .uploads import delete_replaced, image_error_messages, validate_image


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


class PersonLookupSerializer(serializers.ModelSerializer):
    """Just enough to pick someone: no roles, phone or document."""

    full_name = serializers.CharField(source="get_full_name")

    class Meta:
        model = User
        fields = ["id", "full_name", "email", "user_type"]


class UserWithRolesSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField(help_text="Códigos de los roles del usuario.")
    extra_permissions = serializers.SerializerMethodField(
        help_text="Permisos adicionales de la persona, aparte de sus roles."
    )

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
            "extra_permissions",
        ]

    def get_roles(self, user) -> list[str]:
        return sorted(ur.role.code for ur in user.user_roles.all())

    def get_extra_permissions(self, user) -> list[str]:
        return sorted(extra.permission.code for extra in user.extra_permissions.all())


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
    permissions = serializers.ListField(
        child=serializers.CharField(), help_text="Los de sus roles más los adicionales."
    )
    extra_permissions = serializers.ListField(
        child=serializers.CharField(), help_text="Permisos adicionales dados a la persona."
    )
    is_superuser = serializers.BooleanField()


class ExtraPermissionsSerializer(serializers.Serializer):
    """Body of PUT /users/<id>/permissions/: the whole list, it replaces the current one."""

    permissions = serializers.ListField(
        child=serializers.ChoiceField(
            choices=EXTRA_PERMISSIONS,
            error_messages={"invalid_choice": "Ese permiso no se puede dar por persona."},
        ),
        allow_empty=True,
        help_text="portal.manage_content (novedades), portal.manage_home_photos (fotos de "
        "Inicio) y system_config.manage_parameters (parámetros). Lista vacía = ninguno.",
    )

    def validate_permissions(self, value):
        return list(dict.fromkeys(value))


# --- User profile (RF-06 / HU-06) ---------------------------------------------------

STUDENT_DATA_MESSAGE = "Obligatorio para estudiantes."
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
    complementary fields are edited with ProfileUpdateSerializer.
    """

    user_type_display = serializers.CharField(source="get_user_type_display", read_only=True)
    campus_display = serializers.CharField(source="get_campus_display", read_only=True)
    photo = serializers.ImageField(
        read_only=True, allow_null=True, help_text="URL de la foto de perfil; null si no tiene."
    )
    privacy_acceptance_required = serializers.SerializerMethodField(
        help_text=(
            "true si el usuario no ha aceptado la versión vigente de la política de datos: "
            "el frontend debe mostrarla y enviar POST /api/v1/me/privacy-acceptance/."
        )
    )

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
            "campus",
            "campus_display",
            "faculty",
            "position",
            "photo",
            "signature",
            "is_active",
            "privacy_accepted_at",
            "privacy_version",
            "privacy_acceptance_required",
        ]
        read_only_fields = [
            "id",
            "institutional_id",
            "email",
            "first_name",
            "last_name",
            "user_type",
            "is_active",
            "privacy_accepted_at",
            "privacy_version",
        ]

    def get_privacy_acceptance_required(self, user) -> bool:
        return user.privacy_version != privacy_policy_version()


def _text_field_messages(label: str) -> dict:
    return {
        "invalid": f"{label} debe ser un texto.",
        "null": f"{label} no puede ser nulo; envía un texto vacío para borrarlo.",
        "max_length": f"{label} no puede superar {{max_length}} caracteres.",
    }


class ProfileUpdateSerializer(serializers.ModelSerializer):
    """Complementary fields the user can fill in or change (HU-06, CA3 and CA4).

    Only these fields are writable. Institutional fields (email, institutional_id,
    first_name, last_name, user_type, ...) are not part of this serializer, so if the
    client sends them they are ignored and keep their value (HU-06, CA2). Every field
    is optional and can be cleared with an empty text.
    """

    class Meta:
        model = User
        fields = ["phone", "program", "department", "semester", "campus", "faculty", "position"]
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
            "campus": {
                "help_text": "Sede: VALLEDUPAR o AGUACHICA; texto vacío para borrarla.",
                "error_messages": {"invalid_choice": "La sede debe ser VALLEDUPAR o AGUACHICA."},
            },
            "faculty": {"error_messages": _text_field_messages("La facultad")},
            "position": {
                "help_text": "Cargo del personal, p. ej. Auxiliar de biblioteca.",
                "error_messages": _text_field_messages("El cargo"),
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


class MyProfileUpdateSerializer(ProfileUpdateSerializer):
    """PATCH /me/: the complementary fields plus the profile photo.

    The photo goes as multipart/form-data (JPG, PNG or WEBP, up to 5 MB); `photo` with an
    empty value removes it. The other fields can go in the same multipart body or as JSON.
    """

    photo = serializers.ImageField(
        required=False,
        allow_null=True,
        allow_empty_file=False,
        error_messages=image_error_messages("La foto"),
    )

    signature = serializers.JSONField(
        required=False,
        allow_null=True,
        help_text="Firma del personal para las constancias: {path, width, height, signed_at}; "
        "null la quita.",
    )

    class Meta(ProfileUpdateSerializer.Meta):
        fields = [*ProfileUpdateSerializer.Meta.fields, "photo", "signature"]

    def validate_signature(self, value):
        if value is None:
            return None
        signature = SignatureSerializer(data=value)
        if not signature.is_valid():
            raise serializers.ValidationError(SIGNATURE_MESSAGE)
        return signature.validated_data

    def validate_photo(self, photo):
        return validate_image(photo, "La foto")

    def update(self, instance, validated_data):
        old = instance.photo.name if "photo" in validated_data else ""
        user = super().update(instance, validated_data)
        if old != user.photo.name:
            delete_replaced(user.photo.storage, old)
        return user


# --- Signatures drawn on the screen (tablet receipts) ----------------------------------------

SIGNATURE_MESSAGE = "La firma no es válida: vuelve a firmar."
# The `d` of an SVG <path>: only M, L, numbers, spaces and dots (#310).
SIGNATURE_PATH = re.compile(r"^[ML0-9 .]+$")


class SignatureSerializer(serializers.Serializer):
    """Electronic signature drawn on the screen (Ley 527 de 1999), not a digital one."""

    path = serializers.CharField(
        max_length=60000,
        trim_whitespace=False,
        help_text="El `d` de un <path> SVG: solo M, L, números, espacios y puntos.",
    )
    width = serializers.FloatField(min_value=1, help_text="Ancho del panel donde se firmó.")
    height = serializers.FloatField(min_value=1, help_text="Alto del panel donde se firmó.")
    signed_at = serializers.DateTimeField(
        input_formats=["%Y-%m-%d %H:%M", "iso-8601"],
        help_text="Cuándo se firmó: AAAA-MM-DD HH:MM.",
    )

    def validate_path(self, value: str) -> str:
        if not SIGNATURE_PATH.match(value) or not value.lstrip().startswith("M"):
            raise serializers.ValidationError(SIGNATURE_MESSAGE)
        return value

    def to_internal_value(self, data):
        try:
            signature = super().to_internal_value(data)
        except serializers.ValidationError as exc:
            # One message for the person: whatever failed, they sign again.
            raise serializers.ValidationError(SIGNATURE_MESSAGE) from exc
        # Stored as JSON: the moment as text, as it was signed.
        return {**signature, "signed_at": signature["signed_at"].strftime("%Y-%m-%d %H:%M")}


# --- The requester's data in the request forms ("Tus datos") --------------------------------

TERMS_MESSAGE = "Debes aceptar los términos y el tratamiento de datos."
# Form field -> profile field that fills it when the form leaves it empty.
PROFILE_DEFAULTS = {
    "contact_phone": "phone",
    "campus": "campus",
    "faculty": "faculty",
    "program": "program",
    "semester": "semester",
}
REQUESTER_FIELDS = ["contact_phone", "campus", "education_level", "faculty", "program", "semester"]


def accept_terms_field() -> serializers.BooleanField:
    return serializers.BooleanField(
        write_only=True, help_text="Debe ser true: acepta los términos y el tratamiento de datos."
    )


class RequesterDataSerializer(serializers.Serializer):
    """Shared by the four request forms. The form comes prefilled from the profile and the
    person confirms or corrects it; an empty field takes the profile's value. Name, e-mail
    and identification come from the account and are not part of the form."""

    # Fields a student must end up with (from the form or the profile).
    student_required_fields: tuple[str, ...] = ()

    def validate_contact_phone(self, value: str) -> str:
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

    def validate_accept_terms(self, value):
        if value is not True:
            raise serializers.ValidationError(TERMS_MESSAGE)
        return value

    def fill_requester_data(self, attrs: dict) -> dict:
        attrs.pop("accept_terms", None)
        user = self.context["request"].user
        for field, profile_field in PROFILE_DEFAULTS.items():
            attrs[field] = attrs.get(field) or getattr(user, profile_field)
        if user.user_type == UserType.STUDENT:
            missing = {
                field: [STUDENT_DATA_MESSAGE]
                for field in self.student_required_fields
                if not attrs.get(field)
            }
            if missing:
                raise serializers.ValidationError(missing)
        return attrs


# --- Registration -----------------------------------------------------------------------

# shortcut: only the domain is checked, nobody confirms the person owns the address;
# add an e-mail verification or the University's login once the project gets access.
INSTITUTIONAL_DOMAIN = "@unicesar.edu.co"
DOMAIN_MESSAGE = f"Usa tu correo institucional ({INSTITUTIONAL_DOMAIN})."
EMAIL_TAKEN_MESSAGE = "Ya existe una cuenta con ese correo."
ID_TAKEN_MESSAGE = "Ya existe una cuenta con esa identificación."
PRIVACY_REQUIRED_MESSAGE = "Debes aceptar la política de tratamiento de datos personales."
STAFF_MUST_REQUEST_MESSAGE = (
    "Docentes y administrativos envían una solicitud de cuenta y esperan la aprobación de "
    "la biblioteca."
)
STUDENT_MUST_REGISTER_MESSAGE = "Los estudiantes crean su cuenta con el registro."


class RegisterSerializer(ProfileUpdateSerializer):
    """Self-registration of the community with the institutional e-mail.

    Only students: the account is active at once and has no role. Accepting the personal
    data policy is mandatory and is recorded with its version. is_staff, is_superuser and
    roles are not part of this serializer, so they cannot be set here.
    """

    password = serializers.CharField(
        write_only=True, trim_whitespace=False, style={"input_type": "password"}
    )
    accept_privacy = serializers.BooleanField(
        write_only=True,
        help_text="Debe ser true: acepta la política de tratamiento de datos personales.",
    )

    class Meta(ProfileUpdateSerializer.Meta):
        fields = [
            "email",
            "password",
            "institutional_id",
            "first_name",
            "last_name",
            "user_type",
            *ProfileUpdateSerializer.Meta.fields,
            "accept_privacy",
        ]
        extra_kwargs = {
            **ProfileUpdateSerializer.Meta.extra_kwargs,
            # Checked in validate_email(), without case: Ana@ and ana@ are the same account.
            "email": {"validators": [], "help_text": f"Debe terminar en {INSTITUTIONAL_DOMAIN}."},
            "institutional_id": {
                "validators": [UniqueValidator(User.objects.all(), message=ID_TAKEN_MESSAGE)]
            },
        }

    def validate_email(self, value: str) -> str:
        value = value.strip().lower()
        if not value.endswith(INSTITUTIONAL_DOMAIN):
            raise serializers.ValidationError(DOMAIN_MESSAGE)
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(EMAIL_TAKEN_MESSAGE)
        return value

    def validate_accept_privacy(self, value: bool) -> bool:
        if value is not True:
            raise serializers.ValidationError(PRIVACY_REQUIRED_MESSAGE)
        return value

    def validate_user_type(self, value: str) -> str:
        # Older clients may still send TEACHER or ADMINISTRATIVE here: they must not skip
        # the approval.
        if value != UserType.STUDENT:
            raise serializers.ValidationError(STAFF_MUST_REQUEST_MESSAGE)
        return value

    def validate(self, attrs):
        if attrs["user_type"] == UserType.STUDENT:
            missing = {
                field: [STUDENT_DATA_MESSAGE]
                for field in ("program", "semester")
                if not attrs.get(field)
            }
            if missing:
                raise serializers.ValidationError(missing)
        # Unsaved user, so the validators can reject a password similar to the name or e-mail.
        candidate = User(
            **{k: v for k, v in attrs.items() if k not in ("password", "accept_privacy")}
        )
        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return attrs

    def create(self, validated_data):
        validated_data.pop("accept_privacy")
        try:
            with transaction.atomic():
                user = User.objects.create_user(**validated_data)
                return accept_privacy_policy(user)
        except IntegrityError as exc:
            # Someone registered the same e-mail or id between the check and the insert.
            if User.objects.filter(email=validated_data["email"]).exists():
                raise serializers.ValidationError({"email": [EMAIL_TAKEN_MESSAGE]}) from exc
            raise serializers.ValidationError({"institutional_id": [ID_TAKEN_MESSAGE]}) from exc


class RegistrationRequestSerializer(RegisterSerializer):
    """Account request of a teacher or administrative staff member.

    Same data and checks as the registration, but the account is saved pending: inactive
    and not approved, so it cannot log in until the library approves it.
    """

    def validate_user_type(self, value: str) -> str:
        if value == UserType.STUDENT:
            raise serializers.ValidationError(STUDENT_MUST_REGISTER_MESSAGE)
        return value

    def create(self, validated_data):
        return super().create({**validated_data, "is_active": False, "approved_at": None})


class PendingUserSerializer(serializers.ModelSerializer):
    requested_at = serializers.DateTimeField(source="created_at", read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "institutional_id",
            "user_type",
            "requested_at",
        ]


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


# --- Attendance with QR (decision 7) ------------------------------------------------------


class AttendanceQRSerializer(serializers.Serializer):
    """What the frontend draws as a QR: `token`, valid from `valid_from` to `valid_until`."""

    request_id = serializers.IntegerField()
    token = serializers.CharField()
    valid_from = serializers.DateTimeField()
    valid_until = serializers.DateTimeField()


class AttendanceScanSerializer(serializers.Serializer):
    token = serializers.CharField(help_text="El contenido del código QR escaneado.")


class AttendanceRecordSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    request_id = serializers.IntegerField(source="service_request_id")
    user_id = serializers.UUIDField(allow_null=True, help_text="null si no tiene cuenta.")
    full_name = serializers.CharField()
    user_type = serializers.CharField(help_text="STUDENT, TEACHER, ADMINISTRATIVE o vacío.")
    program = serializers.CharField()
    semester = serializers.CharField()
    method = serializers.CharField(help_text="QR o MANUAL.")
    created_at = serializers.DateTimeField()


class AttendanceManualSerializer(serializers.Serializer):
    """Someone with an account (`user`) or, without one, their name."""

    user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True),
        required=False,
        allow_null=True,
        help_text="id de la persona si tiene cuenta; sus datos salen del perfil.",
        error_messages={"does_not_exist": "El usuario no existe o está inactivo."},
    )
    full_name = serializers.CharField(
        required=False, allow_blank=True, max_length=201, help_text="Sin cuenta: obligatorio."
    )
    user_type = serializers.ChoiceField(choices=UserType.choices, required=False, allow_blank=True)
    program = serializers.CharField(required=False, allow_blank=True, max_length=150)
    semester = serializers.CharField(required=False, allow_blank=True, max_length=10)

    def validate(self, attrs):
        if not attrs.get("user") and not attrs.get("full_name", "").strip():
            raise serializers.ValidationError(
                {"full_name": ["Escribe el nombre de quien asistió o elige su cuenta."]}
            )
        return attrs


def category_choices(categories) -> list[tuple[str, str]]:
    return [(str(code), ReasonCategory(code).label) for code in categories]


def reject_category_choices() -> list[tuple[str, str]]:
    """For ENUM_NAME_OVERRIDES: the schema names this choice set RejectReasonCategoryEnum."""
    return category_choices(REJECT_CATEGORIES)


def staff_cancel_category_choices() -> list[tuple[str, str]]:
    return category_choices(STAFF_CANCEL_CATEGORIES)


def tablet_cancel_category_choices() -> list[tuple[str, str]]:
    return category_choices(TABLET_CANCEL_CATEGORIES)


def reason_category_field(categories) -> serializers.ChoiceField:
    """Closed reason of a rejection or cancellation, for the statistics (Power BI).

    Optional while the web and mobile forms add the list; the written `reason` stays.
    """
    codes = [str(category) for category in categories]
    return serializers.ChoiceField(
        choices=category_choices(categories),
        required=False,
        allow_blank=True,
        default="",
        help_text="Categoría del motivo, para las estadísticas. Opcional por ahora.",
        error_messages={"invalid_choice": f"Categoría no válida. Usa: {', '.join(codes)}."},
    )
