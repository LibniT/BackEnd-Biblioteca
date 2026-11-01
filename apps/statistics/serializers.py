import datetime

from django.utils import timezone
from rest_framework import serializers

from apps.core.models import Modality, RequestStatus, RequestType, UserType

MAX_RANGE_DAYS = 731  # two years
DEFAULT_RANGE_DAYS = 365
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

    Without dates, the last 12 months. `to` includes its whole day.
    """

    service = _choice(RequestType.choices, "Servicio")
    status = _choice(RequestStatus.choices, "Estado")
    user_type = _choice(UserType.choices, "Tipo de usuario")
    modality = _choice(Modality.choices, "Modalidad")
    program = serializers.CharField(required=False, max_length=150)

    def get_fields(self):
        # "from" is a Python keyword, so these two are declared here.
        fields = super().get_fields()
        fields["from"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        fields["to"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        return fields

    def validate(self, attrs):
        end = attrs.get("to") or timezone.localdate()
        start = attrs.get("from") or end - datetime.timedelta(days=DEFAULT_RANGE_DAYS)
        if start > end:
            raise serializers.ValidationError({"to": ["«to» no puede ser anterior a «from»."]})
        if (end - start).days > MAX_RANGE_DAYS:
            raise serializers.ValidationError(
                {"to": ["El rango de fechas no puede superar dos años."]}
            )
        return {**attrs, "from": start, "to": end}


class ExportQuerySerializer(StatisticsQuerySerializer):
    format = serializers.ChoiceField(
        choices=[("xlsx", "Excel"), ("csv", "CSV")],
        default="xlsx",
        error_messages={"invalid_choice": "Formato no válido. Usa xlsx o csv."},
    )


class SeriesSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    values = serializers.ListField(child=serializers.IntegerField())


class SummarySerializer(serializers.Serializer):
    """Shape of GET /api/v1/statistics/summary/ (documentation only)."""

    to = serializers.DateField()
    total = serializers.IntegerField()
    by_service = SeriesSerializer()
    by_month = SeriesSerializer()
    by_user_type = SeriesSerializer()
    by_program = SeriesSerializer()
    by_status = SeriesSerializer()
    by_modality = SeriesSerializer()
    message = serializers.CharField(allow_null=True)

    def get_fields(self):
        fields = super().get_fields()
        fields["from"] = serializers.DateField()
        return fields
