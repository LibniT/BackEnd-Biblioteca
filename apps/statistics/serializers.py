import datetime

from django.utils import timezone
from rest_framework import serializers

from apps.core.models import Modality, RequestStatus, RequestType, UserType

from . import powerbi

MAX_RANGE_DAYS = 731  # two years
DEFAULT_MONTHS = 12
DATE_ERRORS = {"invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD."}


def _choice(choices, label):
    values = [value for value, _ in choices]
    return serializers.ChoiceField(
        choices=choices,
        required=False,
        error_messages={"invalid_choice": f"{label} no válido. Usa: {', '.join(values)}."},
    )


class StatisticsQuerySerializer(serializers.Serializer):
    """Filters of the indicators (HU-26). The dates refer to when the service happens.

    A use is a service that already happened or started, so `to` is capped at today: a
    reservation for later this month is not counted yet. Without `from`, the 12 calendar
    months up to `to` (the current one included). `to` includes its whole day.
    """

    service = _choice(RequestType.choices, "Servicio")
    status = _choice(RequestStatus.choices, "Estado")
    user_type = _choice(UserType.choices, "Tipo de usuario")
    modality = _choice(Modality.choices, "Modalidad")
    program = serializers.CharField(required=False, max_length=150)
    department = serializers.CharField(
        required=False, max_length=150, help_text="Dependencia o facultad del perfil."
    )
    campus = serializers.ChoiceField(
        choices=["Valledupar", "Aguachica", "No informado"],
        required=False,
        help_text="Sede, como la devuelve `by_campus`.",
    )

    def get_fields(self):
        # "from" is a Python keyword, so these two are declared here.
        fields = super().get_fields()
        fields["from"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        fields["to"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        return fields

    def validate(self, attrs):
        today = timezone.localdate()
        end = min(attrs.get("to") or today, today)
        start = attrs.get("from") or _months_back(end, DEFAULT_MONTHS - 1)
        if start > today:
            raise serializers.ValidationError(
                {"from": ["«from» no puede ser futura: aún no hay usos que contar."]}
            )
        if start > end:
            raise serializers.ValidationError({"to": ["«to» no puede ser anterior a «from»."]})
        if (end - start).days > MAX_RANGE_DAYS:
            raise serializers.ValidationError(
                {"to": ["El rango de fechas no puede superar dos años."]}
            )
        return {**attrs, "from": start, "to": end}


def _months_back(day: datetime.date, months: int) -> datetime.date:
    """The first day of the month `months` months before the month of `day`."""
    index = day.year * 12 + day.month - 1 - months
    return datetime.date(index // 12, index % 12 + 1, 1)


class ExportQuerySerializer(StatisticsQuerySerializer):
    format = serializers.ChoiceField(
        choices=[("xlsx", "Excel"), ("csv", "CSV"), ("pdf", "PDF")],
        default="xlsx",
        error_messages={"invalid_choice": "Formato no válido. Usa xlsx, csv o pdf."},
    )


class SeriesSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    values = serializers.ListField(child=serializers.IntegerField())


class DecimalSeriesSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    values = serializers.ListField(child=serializers.FloatField())


class TabletLoansSerializer(serializers.Serializer):
    returned = serializers.IntegerField(help_text="Préstamos devueltos en el periodo.")
    average_hours = serializers.FloatField(allow_null=True)
    standard_hours = serializers.IntegerField(help_text="`tablet-loan-hours` (3).")
    up_to_standard = serializers.IntegerField(help_text="Duraron `standard_hours` o menos.")
    under_one_hour = serializers.IntegerField(help_text="Volvieron antes de una hora.")


class SummarySerializer(serializers.Serializer):
    """Shape of GET /api/v1/statistics/summary/ (documentation only)."""

    to = serializers.DateField()
    total = serializers.IntegerField()
    unique_users = serializers.IntegerField(help_text="Personas distintas que usaron servicios.")
    by_service = SeriesSerializer()
    by_month = SeriesSerializer()
    by_semester = SeriesSerializer(help_text="Usos por semestre: AAAA-1 (ene-jun), AAAA-2.")
    by_user_type = SeriesSerializer()
    by_program = SeriesSerializer()
    by_department = SeriesSerializer(help_text="Dependencia (facultad) del perfil del usuario.")
    by_status = SeriesSerializer()
    by_modality = SeriesSerializer()
    by_campus = SeriesSerializer(help_text="Sede de quien pidió el servicio.")
    by_topic = SeriesSerializer(help_text="Tema de la asesoría o línea de formación.")
    by_weekday = SeriesSerializer(help_text="Usos por día de la semana, de lunes a domingo.")
    response_hours = DecimalSeriesSerializer(
        help_text="Horas promedio hasta la primera respuesta del personal, por servicio "
        "(espacios, asesorías y capacitaciones)."
    )
    tablet_loans = TabletLoansSerializer()
    average_rating = serializers.FloatField(
        allow_null=True, help_text="Calificación promedio (1 a 5) de asesorías y capacitaciones."
    )
    rated = serializers.IntegerField(help_text="Servicios calificados.")
    attendees = serializers.IntegerField(help_text="Asistentes registrados (QR o a mano).")
    attendees_by_service = SeriesSerializer()
    by_service_month = serializers.DictField(
        child=SeriesSerializer(),
        help_text="Por servicio (mismas etiquetas de `by_service`): usos por mes.",
    )
    by_service_department = serializers.DictField(
        child=SeriesSerializer(),
        help_text="Por servicio (mismas etiquetas de `by_service`): usos por dependencia.",
    )
    message = serializers.CharField(allow_null=True)

    def get_fields(self):
        fields = super().get_fields()
        fields["from"] = serializers.DateField()
        return fields


class PowerBIQuerySerializer(serializers.Serializer):
    """Range of the Power BI export, by the day the request was made (Bogotá), both included.

    Without `from`, since the first request; without `to`, today.
    """

    def get_fields(self):
        fields = super().get_fields()
        fields["from"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        fields["to"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        return fields

    def validate(self, attrs):
        # The defaults count too: `to` alone may fall before the first request.
        start, end = powerbi.default_range(attrs.get("from"), attrs.get("to"))
        if start > end:
            raise serializers.ValidationError(
                {"to": [f"«to» no puede ser anterior a «from» ({start:%Y-%m-%d})."]}
            )
        return {**attrs, "from": start, "to": end}
