import datetime

from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.validators import UniqueValidator

from apps.core.models import REJECT_CATEGORIES, STAFF_CANCEL_CATEGORIES, RequestStatus, User
from apps.core.serializers import (
    REQUESTER_FIELDS,
    HistoryEntrySerializer,
    RequesterDataSerializer,
    accept_terms_field,
    reason_category_field,
)
from apps.system_config.business_days import (
    int_parameter,
    is_business_day,
    is_within_attention_hours,
    next_business_day,
    notice_error,
)

from .models import TrainingLine, TrainingRequest
from .selectors import active_requests_count

LINE_IN_USE_MESSAGE = (
    "La línea tiene {count} solicitud(es) activa(s). Para desactivarla de todas formas, "
    "repite la petición con ?confirm=true."
)


class LineInUse(APIException):
    """Deactivating a line with active requests needs confirmation (HU-09, CA3)."""

    status_code = status.HTTP_409_CONFLICT
    default_code = "line_in_use"

    def __init__(self, count: int):
        super().__init__(LINE_IN_USE_MESSAGE.format(count=count))
        # Set after the parent, which would turn the number into text.
        self.detail = {"detail": self.detail, "active_requests": count}


class PublicTrainingLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingLine
        fields = ["id", "name", "description"]


class TrainingLineSerializer(serializers.ModelSerializer):
    """Administration of training lines (HU-09)."""

    class Meta:
        model = TrainingLine
        fields = ["id", "name", "description", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            # A form without the checkbox would otherwise create the line inactive.
            "is_active": {"default": True},
            "name": {
                "validators": [
                    UniqueValidator(
                        queryset=TrainingLine.objects.all(),
                        lookup="iexact",
                        message="Ya existe una línea con ese nombre.",
                    )
                ],
                "error_messages": {
                    "required": "El nombre de la línea es obligatorio.",
                    "blank": "El nombre de la línea no puede estar vacío.",
                },
            },
        }

    def validate(self, attrs):
        line = self.instance
        deactivating = line is not None and line.is_active and attrs.get("is_active") is False
        if deactivating and not self.context.get("confirm"):
            count = active_requests_count(line)
            if count:
                raise LineInUse(count)
        return attrs


class TrainingLineBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingLine
        fields = ["id", "name"]


def max_participants() -> int:
    """The training lines are for groups of 20 to 25 people (parameter, default 25)."""
    return int_parameter("training-max-participants", 25)


class TrainingRequestCreateSerializer(RequesterDataSerializer, serializers.ModelSerializer):
    """Input of HU-10 (CA2). The requester's data defaults to the profile; the notes are
    optional."""

    training_line = serializers.PrimaryKeyRelatedField(
        queryset=TrainingLine.objects.all(),
        error_messages={"does_not_exist": "La línea de formación no existe."},
    )
    estimated_participants = serializers.IntegerField(
        min_value=1,
        help_text="De 1 al máximo del parámetro `training-max-participants` (25).",
        error_messages={"min_value": "Debe haber al menos 1 participante."},
    )
    accept_terms = accept_terms_field()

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
            "notes",
            *REQUESTER_FIELDS,
            "accept_terms",
        ]
        extra_kwargs = {
            "objective": {"allow_blank": False},
            "group_or_subject": {"allow_blank": False},
            "notes": {"max_length": 500, "help_text": "Novedades (opcional)."},
        }

    def validate_estimated_participants(self, value: int) -> int:
        maximum = max_participants()
        if value > maximum:
            raise serializers.ValidationError(
                f"Una capacitación es para máximo {maximum} personas; si son más, divide el "
                "grupo en dos solicitudes."
            )
        return value

    def validate_training_line(self, line: TrainingLine) -> TrainingLine:
        if not line.is_active:
            raise serializers.ValidationError(
                "La línea de formación no está disponible para solicitudes."
            )
        return line

    def validate_desired_date(self, day: datetime.date) -> datetime.date:
        if message := notice_error(day):
            raise serializers.ValidationError(message)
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
        return self.fill_requester_data(attrs)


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
            "notes",
            *REQUESTER_FIELDS,
            "proposed_date",
            "proposed_time",
            "quality_rating",
            "quality_comment",
            "created_at",
        ]


# --- Management of training requests (HU-12) ---------------------------------------------

DATE_ERRORS = {"invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD."}
TIME_ERRORS = {"invalid": "La hora no es válida. Usa el formato HH:MM."}


class PersonBriefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField(source="get_full_name")


class ManageTrainingRequestSerializer(serializers.ModelSerializer):
    """A row of the staff inbox. Staff see the requester's e-mail to contact them."""

    id = serializers.IntegerField(source="service_request.id", read_only=True)
    status = serializers.CharField(source="service_request.status", read_only=True)
    status_display = serializers.CharField(
        source="service_request.get_status_display", read_only=True
    )
    requester = serializers.SerializerMethodField()
    training_line = TrainingLineBriefSerializer(read_only=True)
    responsible = PersonBriefSerializer(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(source="service_request.created_at", read_only=True)

    class Meta:
        model = TrainingRequest
        fields = [
            "id",
            "status",
            "status_display",
            "requester",
            "training_line",
            "modality",
            "desired_date",
            "desired_time",
            "proposed_date",
            "proposed_time",
            "estimated_participants",
            "responsible",
            "created_at",
        ]

    def get_requester(self, training) -> dict:
        user = training.service_request.requester
        return {"id": str(user.pk), "name": user.get_full_name(), "email": user.email}


class ManageTrainingRequestDetailSerializer(ManageTrainingRequestSerializer):
    history = HistoryEntrySerializer(source="service_request.history", many=True, read_only=True)

    class Meta(ManageTrainingRequestSerializer.Meta):
        fields = [
            *ManageTrainingRequestSerializer.Meta.fields,
            "objective",
            "group_or_subject",
            "notes",
            *REQUESTER_FIELDS,
            "proposal_accepted",
            "held_at",
            "actual_participants",
            "result",
            "quality_rating",
            "quality_comment",
            "history",
        ]


class TrainingInboxQuerySerializer(serializers.Serializer):
    """Query string of GET /api/v1/trainings/requests/manage/."""

    status = serializers.ChoiceField(
        choices=RequestStatus.choices,
        required=False,
        error_messages={
            "invalid_choice": "Estado no válido. Usa: " + ", ".join(RequestStatus.values) + "."
        },
    )
    line = serializers.IntegerField(
        required=False,
        min_value=1,
        error_messages={
            "invalid": "La línea debe ser el id numérico de la línea.",
            "min_value": "La línea debe ser el id numérico de la línea.",
        },
    )
    responsible = serializers.UUIDField(
        required=False, error_messages={"invalid": "El responsable debe ser el id del usuario."}
    )

    def get_fields(self):
        # "from" is a Python keyword, so these two are declared here.
        fields = super().get_fields()
        fields["from"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        fields["to"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
        return fields

    def validate(self, attrs):
        start, end = attrs.get("from"), attrs.get("to")
        if start and end and start > end:
            raise serializers.ValidationError({"to": ["«to» no puede ser anterior a «from»."]})
        return attrs


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(
        required=False, allow_blank=True, help_text="Motivo o comentario."
    )


class RequiredReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(
        help_text="Motivo; obligatorio.",
        error_messages={
            "required": "Indica el motivo.",
            "blank": "Indica el motivo.",
        },
    )


class ProposeDateSerializer(ReasonSerializer):
    proposed_date = serializers.DateField(
        error_messages={"required": "Indica la fecha propuesta.", **DATE_ERRORS}
    )
    proposed_time = serializers.TimeField(
        error_messages={"required": "Indica la hora propuesta.", **TIME_ERRORS}
    )


class AssignSerializer(serializers.Serializer):
    responsible = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        error_messages={
            "required": "Indica el responsable.",
            "does_not_exist": "El responsable no existe.",
            "incorrect_type": "El responsable debe ser el id del usuario.",
        },
    )


class CloseSerializer(serializers.Serializer):
    result = serializers.CharField(
        error_messages={
            "required": "Registra el resultado de la capacitación.",
            "blank": "Registra el resultado de la capacitación.",
        }
    )
    actual_participants = serializers.IntegerField(
        min_value=0,
        max_value=32767,
        error_messages={
            "required": "Indica cuántas personas participaron.",
            "invalid": "Indica cuántas personas participaron.",
            "min_value": "El número de participantes no puede ser negativo.",
        },
    )
    responsible = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        required=False,
        help_text="Opcional si ya hay un responsable asignado.",
        error_messages={"does_not_exist": "El responsable no existe."},
    )
    held_at = serializers.DateTimeField(
        required=False, help_text="Cuándo se realizó; por defecto, ahora."
    )


class RateTrainingSerializer(serializers.Serializer):
    quality_rating = serializers.IntegerField(
        min_value=1,
        max_value=5,
        help_text="Calificación de la capacitación, de 1 a 5.",
        error_messages={"required": "Califica la capacitación de 1 a 5."},
    )
    comment = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class RejectTrainingSerializer(RequiredReasonSerializer):
    reason_category = reason_category_field(REJECT_CATEGORIES)


class StaffCancelTrainingSerializer(RequiredReasonSerializer):
    reason_category = reason_category_field(STAFF_CANCEL_CATEGORIES)
