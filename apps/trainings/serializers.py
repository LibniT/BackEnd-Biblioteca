import datetime

from django.utils import timezone
from rest_framework import serializers

from apps.system_config.business_days import (
    int_parameter,
    is_business_day,
    is_within_attention_hours,
    next_business_day,
)

from .models import TrainingLine, TrainingRequest

# GeneralParameter (RF-28) that sets how many days in advance a training is requested.
MIN_NOTICE_PARAMETER = "training-min-notice-days"
DEFAULT_MIN_NOTICE_DAYS = 1


class TrainingLineBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingLine
        fields = ["id", "name"]


class TrainingRequestCreateSerializer(serializers.ModelSerializer):
    """Input of HU-10. Every field is required (CA2)."""

    training_line = serializers.PrimaryKeyRelatedField(
        queryset=TrainingLine.objects.all(),
        error_messages={"does_not_exist": "La línea de formación no existe."},
    )
    estimated_participants = serializers.IntegerField(
        min_value=1,
        max_value=32767,
        error_messages={"min_value": "Debe haber al menos 1 participante."},
    )

    class Meta:
        model = TrainingRequest
        fields = [
            "modality",
            "training_line",
            "desired_date",
            "desired_time",
            "objective",
            "group_or_subject",
            "estimated_participants",
        ]
        extra_kwargs = {
            "objective": {"allow_blank": False},
            "group_or_subject": {"allow_blank": False},
        }

    def validate_training_line(self, line: TrainingLine) -> TrainingLine:
        if not line.is_active:
            raise serializers.ValidationError(
                "La línea de formación no está disponible para solicitudes."
            )
        return line

    def validate_desired_date(self, day: datetime.date) -> datetime.date:
        min_days = max(int_parameter(MIN_NOTICE_PARAMETER, DEFAULT_MIN_NOTICE_DAYS), 0)
        earliest = timezone.localdate() + datetime.timedelta(days=min_days)
        if day < earliest:
            suggestion = next_business_day(earliest)
            message = (
                f"La capacitación debe solicitarse con al menos {min_days} día(s) de anticipación."
            )
            raise serializers.ValidationError(_with_suggestion(message, suggestion))
        if not is_business_day(day):
            suggestion = next_business_day(day)
            message = f"El {day.strftime('%d/%m/%Y')} no es un día hábil."
            raise serializers.ValidationError(_with_suggestion(message, suggestion))
        return day

    def validate(self, attrs):
        day, time = attrs["desired_date"], attrs["desired_time"]
        if not is_within_attention_hours(day, time):
            raise serializers.ValidationError(
                {"desired_time": "La hora está fuera del horario de atención de la Biblioteca."}
            )
        return attrs


def _with_suggestion(message: str, suggestion: datetime.date | None) -> str:
    if suggestion is None:
        return message
    return f"{message} Fecha sugerida: {suggestion.strftime('%d/%m/%Y')}."


class TrainingRequestSerializer(serializers.ModelSerializer):
    """Output: the training request together with its current status."""

    id = serializers.IntegerField(source="service_request.id", read_only=True)
    status = serializers.CharField(source="service_request.status", read_only=True)
    status_display = serializers.CharField(
        source="service_request.get_status_display", read_only=True
    )
    training_line = TrainingLineBriefSerializer(read_only=True)
    created_at = serializers.DateTimeField(source="service_request.created_at", read_only=True)

    class Meta:
        model = TrainingRequest
        fields = [
            "id",
            "status",
            "status_display",
            "training_line",
            "modality",
            "desired_date",
            "desired_time",
            "objective",
            "group_or_subject",
            "estimated_participants",
            "created_at",
        ]
