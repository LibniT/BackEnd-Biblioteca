"""Serializers of the general parameters API (RF-28 / HU-28).

Every rule the database also enforces (date and time ranges, unique dates and codes)
is checked here first, so a wrong request answers 400 with a message in Spanish
instead of failing in the database.
"""

from decimal import Decimal

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from apps.core.models import DayOfWeek

from .models import (
    AcademicPeriod,
    AttentionSchedule,
    GeneralParameter,
    Holiday,
    ParameterDataType,
)

DATE_ERRORS = {
    "invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD.",
    "null": "La fecha es obligatoria.",
}
TIME_ERRORS = {
    "invalid": "La hora no es válida. Usa el formato HH:MM.",
    "null": "La hora es obligatoria.",
}

# How each data type has to be written, shown when a value does not match it.
VALUE_FORMAT_HINTS = {
    ParameterDataType.STRING: "",
    ParameterDataType.INTEGER: "Usa un número entero, p. ej. 3.",
    ParameterDataType.DECIMAL: "Usa un número con punto decimal, p. ej. 2.5.",
    ParameterDataType.BOOLEAN: "Usa true/false, sí/no o 1/0.",
    ParameterDataType.DATE: "Usa el formato AAAA-MM-DD.",
    ParameterDataType.TIME: "Usa el formato HH:MM.",
}


def _current(serializer, attrs, field, default=None):
    """Value of `field` after this request: the new one, or the saved one on a PATCH."""
    if field in attrs:
        return attrs[field]
    return getattr(serializer.instance, field, default)


def _excluding_self(serializer, queryset):
    if serializer.instance is not None:
        return queryset.exclude(pk=serializer.instance.pk)
    return queryset


# --- Academic periods ------------------------------------------------------------------


class AcademicPeriodSerializer(serializers.ModelSerializer):
    """Academic period such as 2026-2.

    Two active periods cannot share days, so "the current period" is never ambiguous.
    """

    class Meta:
        model = AcademicPeriod
        fields = ["id", "name", "start_date", "end_date", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "name": {
                "validators": [
                    UniqueValidator(
                        queryset=AcademicPeriod.objects.all(),
                        message="Ya existe un periodo académico con este nombre.",
                    )
                ],
                "error_messages": {
                    "required": "El nombre del periodo es obligatorio.",
                    "null": "El nombre del periodo es obligatorio.",
                    "blank": "El nombre del periodo no puede estar vacío.",
                    "max_length": "El nombre no puede superar {max_length} caracteres.",
                },
            },
            "start_date": {
                "error_messages": {**DATE_ERRORS, "required": "La fecha de inicio es obligatoria."}
            },
            "end_date": {
                "error_messages": {**DATE_ERRORS, "required": "La fecha de fin es obligatoria."}
            },
        }

    def validate(self, attrs):
        start = _current(self, attrs, "start_date")
        end = _current(self, attrs, "end_date")
        if end < start:
            raise serializers.ValidationError(
                {"end_date": ["La fecha de fin no puede ser anterior a la fecha de inicio."]}
            )

        if _current(self, attrs, "is_active", True):
            overlapping = _excluding_self(
                self,
                AcademicPeriod.objects.filter(
                    is_active=True, start_date__lte=end, end_date__gte=start
                ),
            ).first()
            if overlapping is not None:
                raise serializers.ValidationError(
                    {
                        "start_date": [
                            f"Las fechas se cruzan con el periodo activo «{overlapping.name}» "
                            f"({overlapping.start_date} a {overlapping.end_date})."
                        ]
                    }
                )
        return attrs


# --- Holidays --------------------------------------------------------------------------


class HolidaySerializer(serializers.ModelSerializer):
    """A holiday: no reservations or appointments are offered that day (HU-28, CA3)."""

    class Meta:
        model = Holiday
        fields = ["id", "date", "name", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "date": {
                "validators": [
                    UniqueValidator(
                        queryset=Holiday.objects.all(),
                        message="Ya hay un festivo registrado en esta fecha.",
                    )
                ],
                "error_messages": {
                    **DATE_ERRORS,
                    "required": "La fecha del festivo es obligatoria.",
                },
            },
            "name": {
                "error_messages": {
                    "required": "El nombre del festivo es obligatorio.",
                    "null": "El nombre del festivo es obligatorio.",
                    "blank": "El nombre del festivo no puede estar vacío.",
                    "max_length": "El nombre no puede superar {max_length} caracteres.",
                }
            },
        }


# --- Attention schedule ----------------------------------------------------------------


class AttentionScheduleSerializer(serializers.ModelSerializer):
    """Opening hours of the library for one weekday (0 = Monday … 6 = Sunday).

    A weekday can have several ranges (e.g. 7:00-12:00 and 14:00-18:00), but two active
    ranges of the same day cannot overlap.
    """

    day_of_week_display = serializers.CharField(source="get_day_of_week_display", read_only=True)

    class Meta:
        model = AttentionSchedule
        fields = [
            "id",
            "day_of_week",
            "day_of_week_display",
            "opening_time",
            "closing_time",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The unique (day_of_week, opening_time) constraint is checked in validate()
        # with a message in Spanish.
        validators = []
        extra_kwargs = {
            "day_of_week": {
                "error_messages": {
                    "required": "El día de la semana es obligatorio.",
                    "null": "El día de la semana es obligatorio.",
                    "invalid_choice": "Día no válido. Usa un número de 0 (lunes) a 6 (domingo).",
                }
            },
            "opening_time": {
                "error_messages": {**TIME_ERRORS, "required": "La hora de apertura es obligatoria."}
            },
            "closing_time": {
                "error_messages": {**TIME_ERRORS, "required": "La hora de cierre es obligatoria."}
            },
        }

    def validate(self, attrs):
        day = _current(self, attrs, "day_of_week")
        opening = _current(self, attrs, "opening_time")
        closing = _current(self, attrs, "closing_time")
        if closing <= opening:
            raise serializers.ValidationError(
                {"closing_time": ["La hora de cierre debe ser posterior a la hora de apertura."]}
            )

        same_day = _excluding_self(self, AttentionSchedule.objects.filter(day_of_week=day))
        if same_day.filter(opening_time=opening).exists():
            raise serializers.ValidationError(
                {"opening_time": ["Ya existe un horario para ese día que empieza a esa hora."]}
            )
        if _current(self, attrs, "is_active", True):
            overlapping = (
                same_day.filter(is_active=True, opening_time__lt=closing, closing_time__gt=opening)
                .order_by("opening_time")
                .first()
            )
            if overlapping is not None:
                raise serializers.ValidationError(
                    {
                        "opening_time": [
                            "El horario se cruza con otro del mismo día "
                            f"({overlapping.opening_time:%H:%M}-{overlapping.closing_time:%H:%M})."
                        ]
                    }
                )
        return attrs


# --- General parameters ----------------------------------------------------------------


class GeneralParameterSerializer(serializers.ModelSerializer):
    """Configurable institutional rule, e.g. the minimum notice to request a service.

    `value` is always sent as text and is validated against `data_type`; `typed_value`
    returns it already converted. The `code` is what the modules look up, so it cannot
    change once created.
    """

    data_type_display = serializers.CharField(source="get_data_type_display", read_only=True)
    typed_value = serializers.SerializerMethodField(
        help_text="El valor convertido según `data_type` (número, booleano, fecha u hora)."
    )

    class Meta:
        model = GeneralParameter
        fields = [
            "code",
            "value",
            "typed_value",
            "data_type",
            "data_type_display",
            "description",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "code": {
                "validators": [
                    UniqueValidator(
                        queryset=GeneralParameter.objects.all(),
                        message="Ya existe un parámetro con este código.",
                    )
                ],
                "error_messages": {
                    "required": "El código del parámetro es obligatorio.",
                    "null": "El código del parámetro es obligatorio.",
                    "blank": "El código del parámetro no puede estar vacío.",
                    "max_length": "El código no puede superar {max_length} caracteres.",
                    "invalid": (
                        "El código solo puede contener letras, números, guiones y guiones bajos."
                    ),
                },
            },
            "value": {
                "trim_whitespace": True,
                "error_messages": {
                    "required": "El valor es obligatorio.",
                    "null": "El valor es obligatorio.",
                    "blank": "El valor no puede estar vacío.",
                },
            },
            "data_type": {
                "error_messages": {
                    "invalid_choice": (
                        "Tipo de dato no válido. Usa: " + ", ".join(ParameterDataType.values) + "."
                    ),
                }
            },
        }

    @extend_schema_field(OpenApiTypes.ANY)
    def get_typed_value(self, parameter: GeneralParameter):
        return parameter.typed_value

    def validate_code(self, code):
        if self.instance is not None and code != self.instance.code:
            raise serializers.ValidationError(
                "El código no se puede cambiar: los módulos buscan el parámetro por su código."
            )
        return code

    def validate(self, attrs):
        data_type = _current(self, attrs, "data_type", ParameterDataType.STRING)
        candidate = GeneralParameter(value=_current(self, attrs, "value"), data_type=data_type)
        try:
            typed = candidate.typed_value
            if isinstance(typed, Decimal) and not typed.is_finite():
                raise ValueError("not a finite number")
        except (ValueError, KeyError, ArithmeticError, TypeError) as exc:
            hint = VALUE_FORMAT_HINTS[data_type]
            message = f"El valor no es válido para el tipo «{candidate.get_data_type_display()}»."
            raise serializers.ValidationError({"value": [f"{message} {hint}".strip()]}) from exc
        return attrs


# --- Business-day check ----------------------------------------------------------------


class CalendarCheckQuerySerializer(serializers.Serializer):
    """Query string of GET /api/v1/config/calendar/check/."""

    date = serializers.DateField(
        error_messages={**DATE_ERRORS, "required": "Envía la fecha a verificar en `date`."}
    )
    time = serializers.TimeField(required=False, error_messages=TIME_ERRORS)


class HolidayBriefSerializer(serializers.Serializer):
    date = serializers.DateField()
    name = serializers.CharField()


class CalendarCheckSerializer(serializers.Serializer):
    """Answer of GET /api/v1/config/calendar/check/ (documentation only)."""

    date = serializers.DateField()
    day_of_week = serializers.ChoiceField(choices=DayOfWeek.choices)
    is_business_day = serializers.BooleanField(
        help_text="True si la Biblioteca atiende ese día y no es festivo."
    )
    holiday = HolidayBriefSerializer(allow_null=True, help_text="El festivo de esa fecha, o null.")
    time = serializers.TimeField(allow_null=True)
    is_within_attention_hours = serializers.BooleanField(
        allow_null=True,
        help_text="Solo si se envió `time`: true si cae dentro del horario de atención.",
    )
    next_business_day = serializers.DateField(
        allow_null=True,
        help_text="Primer día hábil desde `date` (la misma fecha si ya es hábil).",
    )
    is_valid = serializers.BooleanField(
        help_text="True si la fecha (y la hora, si se envió) se puede usar para agendar."
    )
    message = serializers.CharField(
        allow_null=True, help_text="Por qué no se puede usar la fecha u hora; null si es válida."
    )


class HolidayQuerySerializer(serializers.Serializer):
    """Optional filters of GET /api/v1/config/holidays/: ?year=, ?from=, ?to=."""

    def get_fields(self):
        # `from` is a Python keyword, so the fields are declared here.
        return {
            "year": serializers.IntegerField(
                required=False,
                min_value=1900,
                max_value=2999,
                error_messages={
                    "invalid": "`year` debe ser un año, p. ej. 2026.",
                    "min_value": "`year` debe ser un año, p. ej. 2026.",
                    "max_value": "`year` debe ser un año, p. ej. 2026.",
                },
            ),
            "from": serializers.DateField(required=False, error_messages=DATE_ERRORS),
            "to": serializers.DateField(required=False, error_messages=DATE_ERRORS),
        }

    def validate(self, attrs):
        start, end = attrs.get("from"), attrs.get("to")
        if start and end and end < start:
            raise serializers.ValidationError(
                {"to": ["La fecha final del rango no puede ser anterior a la inicial."]}
            )
        return attrs


class RulesSerializer(serializers.Serializer):
    """Shape of GET /config/rules/ (documentation only)."""

    min_notice_days = serializers.IntegerField(
        help_text="Días de anticipación para capacitaciones, asesorías y reservas."
    )
    cancel_min_hours = serializers.IntegerField(help_text="Hasta cuántas horas antes se cancela.")
    tablet_loan_hours = serializers.IntegerField(help_text="Duración por defecto del préstamo.")
    tablet_max_loan_hours = serializers.IntegerField(help_text="Duración máxima del préstamo.")
    tablet_max_days_ahead = serializers.IntegerField(
        help_text="Con cuántos días de anticipación se puede apartar una tablet."
    )
    tablet_pickup_minutes = serializers.IntegerField(
        help_text="Minutos tras la hora de inicio en que se libera una tablet no recogida."
    )
    advisory_duration_minutes = serializers.IntegerField(help_text="Duración de una asesoría.")
    advisory_max_group = serializers.IntegerField(help_text="Máximo de personas por asesoría.")
    attendance_qr_hours = serializers.IntegerField(
        help_text="Horas de vigencia del QR de asistencia desde el inicio de la sesión."
    )
