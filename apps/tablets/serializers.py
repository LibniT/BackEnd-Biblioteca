"""Serializers of the tablets module (RF-21 to RF-24)."""

import re

from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from apps.core.models import Campus, EducationLevel, RequestStatus
from apps.core.serializers import REQUESTER_FIELDS, RequesterDataSerializer

from .models import (
    DeviceCondition,
    FormatCondition,
    IncidentType,
    LoanIncident,
    Tablet,
    TabletLoan,
)

TERMS_MESSAGE = "Debes aceptar las condiciones de uso para solicitar el préstamo."
DAMAGE_REQUIRED_MESSAGE = "Describe el daño de la tablet."
OTHER_CONDITION_MESSAGE = (
    "Con el estado «Otro», describe el estado del equipo en las observaciones."
)
SIGNATURE_MESSAGE = "La firma no es válida: vuelve a firmar."
# The `d` of an SVG <path>: only M, L, numbers, spaces and dots (#310).
SIGNATURE_PATH = re.compile(r"^[ML0-9 .]+$")


# --- Inventory (HU-21) -------------------------------------------------------------------


class TabletSerializer(serializers.ModelSerializer):
    """A tablet of the inventory. Only OPERATIONAL ones are lent (CA3)."""

    operational_status_display = serializers.CharField(
        source="get_operational_status_display", read_only=True
    )

    class Meta:
        model = Tablet
        fields = [
            "id",
            "internal_code",
            "serial",
            "model",
            "accessories",
            "device_type",
            "brand",
            "asset_value",
            "operational_status",
            "operational_status_display",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "internal_code": {
                "validators": [
                    UniqueValidator(
                        queryset=Tablet.objects.all(),
                        lookup="iexact",
                        message="Ya existe una tablet con este código interno.",
                    )
                ],
                "error_messages": {"required": "El código interno es obligatorio."},
            },
            "serial": {
                "validators": [
                    UniqueValidator(
                        queryset=Tablet.objects.all(),
                        lookup="iexact",
                        message="Ya existe una tablet con este serial.",
                    )
                ],
                "error_messages": {"required": "El serial es obligatorio."},
            },
            "model": {"error_messages": {"required": "El modelo es obligatorio."}},
        }


# --- Request (HU-22) ---------------------------------------------------------------------


class TabletAvailabilityQuerySerializer(serializers.Serializer):
    date = serializers.DateField(
        required=False,
        error_messages={"invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD."},
    )
    hours = serializers.IntegerField(
        required=False, min_value=1, help_text="Duración; por defecto `tablet-loan-hours` (3)."
    )


class TabletAvailabilityBlockSerializer(serializers.Serializer):
    start = serializers.TimeField()
    end = serializers.TimeField()
    available = serializers.IntegerField(help_text="Tablets libres en ese horario.")


class TabletAvailabilityResponseSerializer(serializers.Serializer):
    """Shape of GET /tablets/availability/ (documentation only)."""

    date = serializers.DateField()
    slots = TabletAvailabilityBlockSerializer(many=True)
    message = serializers.CharField(allow_null=True)


class LoanRequestSerializer(RequesterDataSerializer):
    """The loan form. The requester's data defaults to the profile.

    shortcut: the campus is not required here, so the web form keeps working; the mobile
    app asks it of students. Require it once every client sends it.
    """

    date = serializers.DateField(
        error_messages={
            "required": "La fecha es obligatoria.",
            "invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD.",
        }
    )
    start_time = serializers.TimeField(
        help_text="Hora de inicio, dentro del horario de la Biblioteca.",
        error_messages={
            "required": "Elige la hora de inicio del préstamo.",
            "invalid": "La hora no es válida. Usa el formato HH:MM.",
        },
    )
    hours = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Duración en horas: por defecto 3 (`tablet-loan-hours`), máximo 4.",
    )
    accept_terms = serializers.BooleanField(
        help_text="Debe ser true: sin aceptar las condiciones no se registra nada (CA3).",
    )

    contact_phone = serializers.CharField(required=False, allow_blank=True, max_length=20)
    campus = serializers.ChoiceField(choices=Campus.choices, required=False, allow_blank=True)
    education_level = serializers.ChoiceField(
        choices=EducationLevel.choices, required=False, allow_blank=True
    )
    faculty = serializers.CharField(required=False, allow_blank=True, max_length=150)
    program = serializers.CharField(required=False, allow_blank=True, max_length=150)
    semester = serializers.CharField(required=False, allow_blank=True, max_length=10)

    def validate_accept_terms(self, value):
        if value is not True:
            raise serializers.ValidationError(TERMS_MESSAGE)
        return value

    def validate(self, attrs):
        return self.fill_requester_data(attrs)


class NextSlotSerializer(serializers.Serializer):
    date = serializers.DateField()
    start = serializers.CharField()
    end = serializers.CharField()
    available = serializers.IntegerField()


class NoTabletSerializer(serializers.Serializer):
    """Shape of the 409 answer of POST /tablets/loans/ (documentation only)."""

    detail = serializers.CharField()
    next_slots = NextSlotSerializer(many=True)


class LoanSerializer(serializers.ModelSerializer):
    """A loan as its requester sees it."""

    request_id = serializers.IntegerField(source="service_request_id")
    status = serializers.CharField(source="service_request.status")
    status_display = serializers.CharField(source="service_request.get_status_display")
    tablet = serializers.CharField(source="tablet.internal_code", allow_null=True)
    tablet_model = serializers.CharField(source="tablet.model", allow_null=True)

    class Meta:
        model = TabletLoan
        fields = [
            "id",
            "request_id",
            "status",
            "status_display",
            "tablet",
            "tablet_model",
            "reserved_date",
            "start_time",
            "due_date",
            "due_time",
            "conditions_accepted_at",
            *REQUESTER_FIELDS,
        ]


class CancelLoanSerializer(serializers.Serializer):
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Motivo. Opcional para el usuario, obligatorio para el personal.",
    )


# --- Delivery and return (HU-23) ---------------------------------------------------------


class IncidentSerializer(serializers.ModelSerializer):
    incident_type_display = serializers.CharField(source="get_incident_type_display")
    loan_id = serializers.IntegerField()
    request_id = serializers.IntegerField(source="loan.service_request_id")
    tablet = serializers.CharField(source="loan.tablet.internal_code", allow_null=True)
    requester = serializers.CharField(source="loan.service_request.requester.get_full_name")
    reported_by = serializers.CharField(
        source="reported_by.get_full_name", allow_null=True, help_text="null = el sistema."
    )

    class Meta:
        model = LoanIncident
        fields = [
            "id",
            "loan_id",
            "request_id",
            "tablet",
            "requester",
            "incident_type",
            "incident_type_display",
            "description",
            "reported_by",
            "created_at",
        ]


class StaffLoanSerializer(LoanSerializer):
    """A loan with its requester, delivery, return and incidents, for the staff."""

    requester = serializers.CharField(source="service_request.requester.get_full_name")
    requester_email = serializers.EmailField(source="service_request.requester.email")
    requester_institutional_id = serializers.CharField(
        source="service_request.requester.institutional_id"
    )
    requester_program = serializers.CharField(source="service_request.requester.program")
    tablet_serial = serializers.CharField(source="tablet.serial", allow_null=True)
    tablet_brand = serializers.CharField(source="tablet.brand", allow_null=True)
    tablet_device_type = serializers.CharField(source="tablet.device_type", allow_null=True)
    tablet_asset_value = serializers.IntegerField(source="tablet.asset_value", allow_null=True)
    delivery = serializers.SerializerMethodField()
    return_record = serializers.SerializerMethodField()
    incidents = IncidentSerializer(many=True, read_only=True)
    receipt_code = serializers.CharField(
        help_text="SHA-256 de la constancia; vacío hasta registrar la devolución."
    )

    class Meta(LoanSerializer.Meta):
        fields = [
            *LoanSerializer.Meta.fields,
            "requester",
            "requester_email",
            "requester_institutional_id",
            "requester_program",
            "tablet_serial",
            "tablet_brand",
            "tablet_device_type",
            "tablet_asset_value",
            "delivery",
            "return_record",
            "incidents",
            "receipt_code",
        ]

    def _record(self, loan, name, fields) -> dict | None:
        # The missing reverse one-to-one raises an AttributeError subclass: getattr gives None.
        record = getattr(loan, name, None)
        if record is None:
            return None
        return {field: getattr(record, field) for field in fields} | {
            "responsible": record.responsible.get_full_name(),
            "responsible_position": record.responsible.position,
        }

    def get_delivery(self, loan) -> dict | None:
        return self._record(
            loan,
            "delivery",
            [
                "delivered_at",
                "device_condition",
                "format_condition",
                "accessories",
                "observations",
                "signature",
            ],
        )

    def get_return_record(self, loan) -> dict | None:
        return self._record(
            loan,
            "return_record",
            [
                "returned_at",
                "device_condition",
                "accessories",
                "observations",
                "is_late",
                "late_minutes",
            ],
        )


class StaffLoanQuerySerializer(serializers.Serializer):
    tablet = serializers.CharField(required=False, help_text="Código interno de la tablet.")
    user = serializers.CharField(
        required=False, help_text="Correo, nombres o identificación del usuario."
    )
    search = serializers.CharField(
        required=False,
        help_text="Radicado (TB-12 o 12, el `id` del préstamo), código de tablet, correo, "
        "nombres o identificación.",
    )
    date = serializers.DateField(required=False)
    status = serializers.CharField(
        required=False, help_text="Uno o varios estados separados por coma: PENDING,APPROVED."
    )
    # allow_null: when absent it stays None (a plain BooleanField would read it as false).
    has_incident = serializers.BooleanField(
        required=False, allow_null=True, help_text="true: solo préstamos con novedades."
    )

    def validate_status(self, value: str) -> list[str]:
        statuses = [part.strip() for part in value.split(",") if part.strip()]
        unknown = [status for status in statuses if status not in RequestStatus.values]
        if unknown:
            raise serializers.ValidationError(
                f"Estado no válido: {', '.join(unknown)}. Usa: {', '.join(RequestStatus.values)}."
            )
        return statuses


class ConditionSerializer(serializers.Serializer):
    device_condition = serializers.ChoiceField(
        choices=DeviceCondition.choices,
        error_messages={"required": "Indica el estado del equipo."},
    )
    accessories = serializers.CharField(required=False, allow_blank=True)
    observations = serializers.CharField(required=False, allow_blank=True)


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
            return super().to_internal_value(data)
        except serializers.ValidationError as exc:
            # One message for the person: whatever failed, they sign again.
            raise serializers.ValidationError(SIGNATURE_MESSAGE) from exc


class DeliverSerializer(ConditionSerializer):
    tablet = serializers.SlugRelatedField(
        slug_field="internal_code",
        queryset=Tablet.objects.all(),
        help_text="Código interno de la tablet que se entrega (el del código de barras).",
        error_messages={
            "required": "Escanea o escribe el código de la tablet que entregas.",
            "does_not_exist": "No existe una tablet con ese código.",
        },
    )
    format_condition = serializers.ChoiceField(
        choices=FormatCondition.choices,
        required=False,
        allow_blank=True,
        help_text="Estado como lo nombra el formato de la constancia: NEW, OPTIMAL u OTHER.",
    )
    signature = SignatureSerializer(
        required=False, allow_null=True, help_text="Firma del usuario; null si firmó en papel."
    )

    def validate(self, attrs):
        if (
            attrs.get("format_condition") == FormatCondition.OTHER
            and not attrs.get("observations", "").strip()
        ):
            raise serializers.ValidationError({"observations": [OTHER_CONDITION_MESSAGE]})
        signature = attrs.get("signature")
        if signature:
            # Stored as JSON: the moment as text, as it was signed.
            attrs["signature"] = {
                **signature,
                "signed_at": signature["signed_at"].strftime("%Y-%m-%d %H:%M"),
            }
        return attrs


class ReturnSerializer(ConditionSerializer):
    damage_description = serializers.CharField(
        required=False, allow_blank=True, help_text="Obligatoria si el equipo vuelve dañado."
    )
    missing_accessories = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Accesorios que no se devolvieron; crea una novedad.",
    )

    def validate(self, attrs):
        if (
            attrs["device_condition"] == DeviceCondition.DAMAGED
            and not attrs.get("damage_description", "").strip()
        ):
            raise serializers.ValidationError({"damage_description": [DAMAGE_REQUIRED_MESSAGE]})
        return attrs


# --- Incidents (HU-24) -------------------------------------------------------------------


class IncidentQuerySerializer(serializers.Serializer):
    type = serializers.ChoiceField(
        choices=IncidentType.choices,
        required=False,
        error_messages={"invalid_choice": "Tipo de novedad no válido."},
    )
    # "from" is a Python keyword: declared through the class namespace.
    locals()["from"] = serializers.DateField(required=False)
    to = serializers.DateField(required=False)
