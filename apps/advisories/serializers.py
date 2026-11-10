"""Serializers of the advisories module (RF-13, RF-14, RF-15)."""

from django.db import transaction
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from apps.core.models import DayOfWeek, RequestStatus, User, UserRole
from apps.core.rbac import FACILITATOR_ROLE_CODE

from . import services
from .models import (
    AdvisoryAppointment,
    AdvisorySchedule,
    AdvisoryScheduleDay,
    AdvisoryScheduleException,
    AdvisorySlot,
    AdvisoryTopic,
    ExceptionType,
)

END_TIME_MESSAGE = "La hora de fin debe ser posterior a la hora de inicio."
END_DATE_MESSAGE = "El fin de vigencia no puede ser anterior al inicio."
DURATION_MESSAGE = "La duración de la franja no cabe en el horario de la jornada."
DAYS_MESSAGE = "Elige al menos un día de la semana."
EXCEPTION_DATE_MESSAGE = "La fecha debe estar dentro de la vigencia de la jornada."
FULL_DAY_TIMES_MESSAGE = "Una excepción de día completo no lleva horas."
PARTIAL_TIMES_MESSAGE = "Una excepción por franja necesita hora de inicio y de fin."
FACILITATOR_MESSAGE = "El facilitador debe ser un usuario activo con el rol Facilitador."


class AppointmentToReviewSerializer(serializers.Serializer):
    """A booked appointment left outside the schedule by a change (HU-13, CA3)."""

    id = serializers.IntegerField()
    request_id = serializers.IntegerField(source="service_request_id")
    date = serializers.DateField(source="slot.date")
    start_time = serializers.TimeField(source="slot.start_time")
    requester = serializers.CharField(source="service_request.requester.get_full_name")
    requester_email = serializers.EmailField(source="service_request.requester.email")


def _appointments_to_review(obj) -> list:
    """Booked appointments in the slots generate_slots() left untouched (set by the view)."""
    slots = getattr(obj, "slots_to_review", [])
    if not slots:
        return []
    appointments = AdvisoryAppointment.objects.filter(
        slot__in=slots, service_request__status=RequestStatus.APPROVED
    ).select_related("slot", "service_request__requester")
    return AppointmentToReviewSerializer(appointments, many=True).data


# --- Configuration (HU-13) ---------------------------------------------------------------


class AdvisoryTopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvisoryTopic
        fields = ["id", "name", "description", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "name": {
                "validators": [
                    UniqueValidator(
                        queryset=AdvisoryTopic.objects.all(),
                        lookup="iexact",
                        message="Ya existe un tema con este nombre.",
                    )
                ],
                "error_messages": {
                    "required": "El nombre del tema es obligatorio.",
                    "blank": "El nombre del tema no puede estar vacío.",
                },
            }
        }


class AdvisoryScheduleSerializer(serializers.ModelSerializer):
    """A recurring schedule; saving a valid one generates its slots (HU-13, CA1)."""

    topic = serializers.PrimaryKeyRelatedField(queryset=AdvisoryTopic.objects.all())
    facilitator = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(
            is_active=True,
            pk__in=UserRole.objects.filter(
                role__code=FACILITATOR_ROLE_CODE, role__is_active=True
            ).values("user"),
        ),
        help_text="Usuario con el rol `facilitador` (GET /users/?role=facilitador).",
        error_messages={"does_not_exist": FACILITATOR_MESSAGE},
    )
    topic_name = serializers.CharField(source="topic.name", read_only=True)
    facilitator_name = serializers.CharField(source="facilitator.get_full_name", read_only=True)
    days = serializers.ListField(
        child=serializers.ChoiceField(choices=DayOfWeek.choices),
        allow_empty=False,
        write_only=True,  # read back in to_representation(): the model has a related table
        help_text="Días de la semana: 0 = lunes … 6 = domingo.",
        error_messages={"empty": DAYS_MESSAGE},
    )
    appointments_to_review = serializers.SerializerMethodField(
        help_text="Citas agendadas que quedaron fuera de la jornada tras el cambio."
    )

    class Meta:
        model = AdvisorySchedule
        fields = [
            "id",
            "topic",
            "topic_name",
            "facilitator",
            "facilitator_name",
            "days",
            "start_date",
            "end_date",
            "start_time",
            "end_time",
            "slot_duration",
            "capacity",
            "modality",
            "is_active",
            "appointments_to_review",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "slot_duration": {"min_value": 5},
            "capacity": {"min_value": 1},
        }

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["days"] = sorted(day.day_of_week for day in instance.days.all())
        return data

    def get_appointments_to_review(self, obj) -> list[dict]:
        return _appointments_to_review(obj)

    def validate(self, attrs):
        instance = self.instance
        values = {
            field: attrs.get(field, getattr(instance, field, None))
            for field in (
                "topic",
                "facilitator",
                "start_date",
                "end_date",
                "start_time",
                "end_time",
                "slot_duration",
                "capacity",
                "modality",
                "is_active",
            )
        }
        if values["is_active"] is None:
            values["is_active"] = True
        if values["end_date"] < values["start_date"]:
            raise serializers.ValidationError({"end_date": [END_DATE_MESSAGE]})
        if values["end_time"] <= values["start_time"]:
            raise serializers.ValidationError({"end_time": [END_TIME_MESSAGE]})
        minutes = (values["end_time"].hour * 60 + values["end_time"].minute) - (
            values["start_time"].hour * 60 + values["start_time"].minute
        )
        if values["slot_duration"] > minutes:
            raise serializers.ValidationError({"slot_duration": [DURATION_MESSAGE]})
        days = attrs.get("days")
        if days is None:
            days = list(instance.days.values_list("day_of_week", flat=True))
        candidate = AdvisorySchedule(pk=getattr(instance, "pk", None), **values)
        services.validate_session_overlap(candidate, set(days))  # HU-13, CA2
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        days = set(validated_data.pop("days"))
        schedule = AdvisorySchedule.objects.create(**validated_data)
        AdvisoryScheduleDay.objects.bulk_create(
            AdvisoryScheduleDay(schedule=schedule, day_of_week=day) for day in days
        )
        schedule.slots_to_review = services.generate_slots(schedule)
        return schedule

    @transaction.atomic
    def update(self, instance, validated_data):
        days = validated_data.pop("days", None)
        schedule = super().update(instance, validated_data)
        if days is not None:
            schedule.days.exclude(day_of_week__in=days).delete()
            existing = set(schedule.days.values_list("day_of_week", flat=True))
            AdvisoryScheduleDay.objects.bulk_create(
                AdvisoryScheduleDay(schedule=schedule, day_of_week=day)
                for day in set(days) - existing
            )
        schedule.slots_to_review = services.generate_slots(schedule)
        return schedule


class AdvisoryExceptionSerializer(serializers.ModelSerializer):
    """A date (or part of it) without advisories; its free slots stop being offered and
    the booked ones are listed for review (HU-13, CA3)."""

    appointments_to_review = serializers.SerializerMethodField(
        help_text="Citas agendadas en las franjas excluidas: hay que avisarles o reprogramarlas."
    )

    class Meta:
        model = AdvisoryScheduleException
        fields = [
            "id",
            "date",
            "exception_type",
            "start_time",
            "end_time",
            "reason",
            "appointments_to_review",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def get_appointments_to_review(self, obj) -> list[dict]:
        return _appointments_to_review(obj)

    def validate(self, attrs):
        schedule = self.context["schedule"]
        instance = self.instance
        date = attrs.get("date", getattr(instance, "date", None))
        kind = attrs.get(
            "exception_type", getattr(instance, "exception_type", ExceptionType.FULL_DAY)
        )
        start = attrs.get("start_time", getattr(instance, "start_time", None))
        end = attrs.get("end_time", getattr(instance, "end_time", None))
        if not schedule.start_date <= date <= schedule.end_date:
            raise serializers.ValidationError({"date": [EXCEPTION_DATE_MESSAGE]})
        if kind == ExceptionType.FULL_DAY and (start or end):
            raise serializers.ValidationError({"start_time": [FULL_DAY_TIMES_MESSAGE]})
        if kind == ExceptionType.PARTIAL:
            if not (start and end):
                raise serializers.ValidationError({"start_time": [PARTIAL_TIMES_MESSAGE]})
            if end <= start:
                raise serializers.ValidationError({"end_time": [END_TIME_MESSAGE]})
        return attrs


# --- Booking (HU-14) ---------------------------------------------------------------------


class PublicTopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvisoryTopic
        fields = ["id", "name", "description"]


class AvailableSlotSerializer(serializers.ModelSerializer):
    facilitator = serializers.CharField(source="schedule.facilitator.get_full_name")
    modality = serializers.CharField(source="schedule.modality")
    free = serializers.IntegerField(help_text="Cupos libres.")

    class Meta:
        model = AdvisorySlot
        fields = ["id", "date", "start_time", "end_time", "facilitator", "modality", "free"]


class SlotQuerySerializer(serializers.Serializer):
    # "from" is a Python keyword: declared through the class namespace.
    locals()["from"] = serializers.DateField(required=False)
    to = serializers.DateField(required=False)


class TopicSuggestionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    next_date = serializers.DateField()


class SlotSuggestionsSerializer(serializers.Serializer):
    next_date = serializers.DateField(
        allow_null=True, help_text="Próxima fecha con cupo de este tema después del rango."
    )
    other_topics = TopicSuggestionSerializer(many=True)


class SlotListResponseSerializer(serializers.Serializer):
    """Shape of GET /advisories/topics/<id>/slots/ (documentation only)."""

    topic = PublicTopicSerializer()
    start = serializers.DateField()
    end = serializers.DateField()
    slots = AvailableSlotSerializer(many=True)
    message = serializers.CharField(allow_null=True)
    suggestions = SlotSuggestionsSerializer(allow_null=True)


class AppointmentSerializer(serializers.ModelSerializer):
    """An appointment as its requester sees it."""

    request_id = serializers.IntegerField(source="service_request_id", read_only=True)
    status = serializers.CharField(source="service_request.status", read_only=True)
    status_display = serializers.CharField(
        source="service_request.get_status_display", read_only=True
    )
    topic = serializers.CharField(source="slot.schedule.topic.name", read_only=True)
    facilitator = serializers.CharField(
        source="slot.schedule.facilitator.get_full_name", read_only=True
    )
    date = serializers.DateField(source="slot.date", read_only=True)
    start_time = serializers.TimeField(source="slot.start_time", read_only=True)
    end_time = serializers.TimeField(source="slot.end_time", read_only=True)
    modality = serializers.CharField(source="slot.schedule.modality", read_only=True)

    class Meta:
        model = AdvisoryAppointment
        fields = [
            "id",
            "request_id",
            "status",
            "status_display",
            "slot",
            "topic",
            "facilitator",
            "date",
            "start_time",
            "end_time",
            "modality",
            "need_description",
            "rescheduled_from",
            "cancelled_at",
            "created_at",
        ]
        read_only_fields = fields


class BookAppointmentSerializer(serializers.Serializer):
    slot = serializers.PrimaryKeyRelatedField(
        queryset=AdvisorySlot.objects.all(),
        error_messages={"does_not_exist": "La franja no existe."},
    )
    need_description = serializers.CharField(
        max_length=2000,
        error_messages={
            "required": "Describe tu necesidad de atención.",
            "blank": "Describe tu necesidad de atención.",
        },
    )


class RescheduleSerializer(serializers.Serializer):
    slot = serializers.PrimaryKeyRelatedField(
        queryset=AdvisorySlot.objects.all(),
        error_messages={"does_not_exist": "La franja no existe."},
    )


# --- Facilitator agenda (HU-15) ----------------------------------------------------------


class AgendaQuerySerializer(serializers.Serializer):
    view = serializers.ChoiceField(
        choices=[("day", "Día"), ("week", "Semana")],
        default="day",
        error_messages={"invalid_choice": "Vista no válida. Usa day o week."},
    )
    date = serializers.DateField(
        required=False,
        error_messages={"invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD."},
    )


class AgendaAppointmentSerializer(serializers.ModelSerializer):
    """One appointment of the facilitator's agenda (HU-15, CA1)."""

    status = serializers.CharField(source="service_request.status")
    topic = serializers.CharField(source="slot.schedule.topic.name")
    date = serializers.DateField(source="slot.date")
    start_time = serializers.TimeField(source="slot.start_time")
    end_time = serializers.TimeField(source="slot.end_time")
    requester = serializers.CharField(source="service_request.requester.get_full_name")

    class Meta:
        model = AdvisoryAppointment
        fields = ["id", "status", "topic", "date", "start_time", "end_time", "requester"]


class AgendaResponseSerializer(serializers.Serializer):
    """Shape of GET /advisories/agenda/ (documentation only)."""

    view = serializers.CharField()
    start = serializers.DateField()
    end = serializers.DateField()
    appointments = AgendaAppointmentSerializer(many=True)


class AppointmentDetailSerializer(AgendaAppointmentSerializer):
    """The appointment with its requester's data and need (HU-15, CA2)."""

    requester_email = serializers.EmailField(source="service_request.requester.email")
    requester_program = serializers.CharField(source="service_request.requester.program")
    modality = serializers.CharField(source="slot.schedule.modality")

    class Meta(AgendaAppointmentSerializer.Meta):
        fields = [
            *AgendaAppointmentSerializer.Meta.fields,
            "modality",
            "requester_email",
            "requester_program",
            "need_description",
            "attended",
            "result",
        ]


class RecordAppointmentSerializer(serializers.Serializer):
    attended = serializers.BooleanField(
        help_text="true = asistió; false = inasistencia.",
        error_messages={"required": "Indica si la persona asistió."},
    )
    result = serializers.CharField(required=False, allow_blank=True, max_length=4000)
