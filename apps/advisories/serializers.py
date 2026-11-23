"""Serializers of the advisories module (RF-13, RF-14, RF-15)."""

import datetime

from django.db.models import Q
from rest_framework import serializers

from apps.core.models import Modality, RequestStatus, User, UserType
from apps.core.rbac import FACILITATOR_ROLE_CODE
from apps.core.serializers import (
    MOBILE_PATTERN,
    PHONE_MESSAGE,
    SEMESTER_PATTERN,
    HistoryEntrySerializer,
)
from apps.system_config.business_days import notice_error

from . import services
from .models import AdvisoryAppointment, AdvisoryTopic, EducationLevel

MANAGE_ADVISORIES = "advisories.manage_advisories"
STUDENT_DATA_MESSAGE = "Obligatorio para estudiantes."
TERMS_MESSAGE = "Debes aceptar los términos y el tratamiento de datos."
MEMBERS_MESSAGE = "Escribe el nombre de cada uno de los otros {count} integrante(s)."
FACILITATOR_MESSAGE = "El facilitador debe ser un usuario activo con el rol Facilitador."
DATE_ERRORS = {"invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD."}
# Answer 1.1: an advisory is in person or virtual (no hybrid). Named in SPECTACULAR_SETTINGS.
ADVISORY_MODALITIES = [(Modality.IN_PERSON, "Presencial"), (Modality.VIRTUAL, "Virtual")]
TIME_ERRORS = {"invalid": "La hora no es válida. Usa el formato HH:MM."}


# --- Topics (HU-13) ------------------------------------------------------------------------


class AdvisoryTopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvisoryTopic
        fields = ["id", "name", "description", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class PublicTopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvisoryTopic
        fields = ["id", "name", "description"]


# --- Requests (HU-14) ------------------------------------------------------------------------


def _date_error(day: datetime.date, time: datetime.time) -> str | None:
    """Notice (table 2.5), business day, opening hours and academic period (answer 1.1)."""
    if message := notice_error(day):
        return message
    end = datetime.datetime.combine(day, time) + datetime.timedelta(
        minutes=services.duration_minutes()
    )
    return services.calendar_error(day, time, end.time() if end.date() == day else time.max)


class DesiredDateMixin:
    def validate_desired_date_and_time(self, attrs):
        day = attrs.get("desired_date")
        time = attrs.get("desired_time")
        if day and time and (message := _date_error(day, time)):
            raise serializers.ValidationError({"desired_date": [message]})


class AppointmentRequestSerializer(DesiredDateMixin, serializers.ModelSerializer):
    """The advisory form (answer 1.1, question 5). The requester's name and e-mail come
    from the account; program and semester default to the profile."""

    topic = serializers.PrimaryKeyRelatedField(
        queryset=AdvisoryTopic.objects.filter(is_active=True),
        error_messages={"does_not_exist": "El tema no existe o no está disponible."},
    )
    modality = serializers.ChoiceField(choices=ADVISORY_MODALITIES)
    group_size = serializers.IntegerField(
        min_value=1, help_text="Cantidad de personas, incluido quien solicita."
    )
    members = serializers.ListField(
        child=serializers.CharField(max_length=150),
        required=False,
        default=list,
        help_text="Nombres completos de los demás integrantes (group_size - 1).",
    )
    accept_terms = serializers.BooleanField(
        write_only=True, help_text="Debe ser true: acepta los términos y el tratamiento de datos."
    )

    class Meta:
        model = AdvisoryAppointment
        fields = [
            "topic",
            "modality",
            "need_description",
            "desired_date",
            "desired_time",
            "education_level",
            "faculty",
            "program",
            "semester",
            "subject",
            "group_size",
            "members",
            "contact_phone",
            "accept_terms",
        ]
        extra_kwargs = {
            "need_description": {"allow_blank": False, "max_length": 2000},
            "desired_date": {"error_messages": DATE_ERRORS},
            "desired_time": {"error_messages": TIME_ERRORS},
            "education_level": {"choices": EducationLevel.choices},
        }

    def validate_accept_terms(self, value):
        if value is not True:
            raise serializers.ValidationError(TERMS_MESSAGE)
        return value

    def validate_group_size(self, value):
        maximum = services.max_group_size()
        if value > maximum:
            raise serializers.ValidationError(
                f"Una asesoría es para máximo {maximum} personas; para grupos más grandes "
                "solicita una capacitación."
            )
        return value

    def validate_contact_phone(self, value):
        digits = value.replace(" ", "").replace("-", "").removeprefix("+57")
        if value and not MOBILE_PATTERN.match(digits):
            raise serializers.ValidationError(PHONE_MESSAGE)
        return digits

    def validate_semester(self, value):
        if value and not SEMESTER_PATTERN.match(value):
            raise serializers.ValidationError(
                "El semestre debe ser un número (p. ej. 5) o un periodo académico (p. ej. 2026-1)."
            )
        return value

    def validate(self, attrs):
        attrs.pop("accept_terms")
        user = self.context["request"].user
        attrs["program"] = attrs.get("program") or user.program
        attrs["semester"] = attrs.get("semester") or user.semester
        if user.user_type == UserType.STUDENT:
            missing = {f: [STUDENT_DATA_MESSAGE] for f in ("program", "semester") if not attrs[f]}
            if missing:
                raise serializers.ValidationError(missing)
        members = [name.strip().upper() for name in attrs.get("members", []) if name.strip()]
        if len(members) != attrs["group_size"] - 1:
            count = attrs["group_size"] - 1
            raise serializers.ValidationError({"members": [MEMBERS_MESSAGE.format(count=count)]})
        attrs["members"] = members
        self.validate_desired_date_and_time(attrs)
        return attrs


class RescheduleSerializer(DesiredDateMixin, serializers.Serializer):
    desired_date = serializers.DateField(error_messages=DATE_ERRORS)
    desired_time = serializers.TimeField(error_messages=TIME_ERRORS)

    def validate(self, attrs):
        self.validate_desired_date_and_time(attrs)
        return attrs


class AppointmentSerializer(serializers.ModelSerializer):
    """A request as its requester sees it."""

    request_id = serializers.IntegerField(source="service_request_id", read_only=True)
    status = serializers.CharField(source="service_request.status", read_only=True)
    status_display = serializers.CharField(
        source="service_request.get_status_display", read_only=True
    )
    topic = serializers.CharField(source="topic.name", read_only=True)
    topic_id = serializers.IntegerField(read_only=True)
    facilitator = serializers.SerializerMethodField()
    attended = serializers.BooleanField(read_only=True, allow_null=True)
    quality_rating = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = AdvisoryAppointment
        fields = [
            "id",
            "request_id",
            "status",
            "status_display",
            "topic_id",
            "topic",
            "modality",
            "need_description",
            "desired_date",
            "desired_time",
            "scheduled_date",
            "start_time",
            "end_time",
            "facilitator",
            "virtual_link",
            "education_level",
            "faculty",
            "program",
            "semester",
            "subject",
            "group_size",
            "members",
            "contact_phone",
            "rescheduled_from",
            "cancelled_at",
            "created_at",
            "attended",
            "quality_rating",
            "quality_comment",
        ]
        read_only_fields = fields

    def get_facilitator(self, appointment) -> str | None:
        return appointment.facilitator.get_full_name() if appointment.facilitator else None


class OptionalReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class AdvisoryReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=1000,
        error_messages={"required": "Indica el motivo.", "blank": "Indica el motivo."},
    )


# --- Librarian's inbox ---------------------------------------------------------------------


class AdvisoryRequesterSerializer(serializers.Serializer):
    name = serializers.CharField(source="get_full_name")
    email = serializers.EmailField()
    user_type = serializers.CharField()
    user_type_display = serializers.CharField(source="get_user_type_display")
    phone = serializers.CharField()


class ManageAppointmentSerializer(AppointmentSerializer):
    requester = AdvisoryRequesterSerializer(source="service_request.requester", read_only=True)
    result = serializers.CharField(read_only=True)

    class Meta(AppointmentSerializer.Meta):
        fields = [*AppointmentSerializer.Meta.fields, "requester", "result"]
        read_only_fields = fields


class ManageAppointmentDetailSerializer(ManageAppointmentSerializer):
    history = HistoryEntrySerializer(source="service_request.history", many=True, read_only=True)

    class Meta(ManageAppointmentSerializer.Meta):
        fields = [*ManageAppointmentSerializer.Meta.fields, "history"]
        read_only_fields = fields


class InboxQuerySerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=RequestStatus.choices, required=False)
    topic = serializers.IntegerField(required=False)
    # "from" is a Python keyword: declared through the class namespace.
    locals()["from"] = serializers.DateField(required=False, error_messages=DATE_ERRORS)
    to = serializers.DateField(required=False, error_messages=DATE_ERRORS)
    search = serializers.CharField(required=False, allow_blank=True)


def _facilitators():
    return User.objects.filter(is_active=True).filter(
        Q(user_roles__role__code=FACILITATOR_ROLE_CODE, user_roles__role__is_active=True)
        | Q(
            user_roles__role__is_active=True,
            user_roles__role__role_permissions__permission__code=MANAGE_ADVISORIES,
        )
    )


class ApproveSerializer(serializers.Serializer):
    scheduled_date = serializers.DateField(error_messages=DATE_ERRORS)
    start_time = serializers.TimeField(error_messages=TIME_ERRORS)
    end_time = serializers.TimeField(
        required=False,
        error_messages=TIME_ERRORS,
        help_text="Sin ella, dura lo que fija `advisory-duration-minutes` (por defecto 60).",
    )
    facilitator = serializers.PrimaryKeyRelatedField(
        queryset=_facilitators().distinct(),
        required=False,
        help_text="Quién la atiende; por defecto, quien aprueba.",
        error_messages={"does_not_exist": FACILITATOR_MESSAGE},
    )
    virtual_link = serializers.URLField(
        required=False, allow_blank=True, max_length=500, help_text="Obligatorio si es virtual."
    )
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)


# --- Facilitator agenda (HU-15) ----------------------------------------------------------


class AgendaQuerySerializer(serializers.Serializer):
    view = serializers.ChoiceField(
        choices=[("day", "Día"), ("week", "Semana")],
        default="day",
        error_messages={"invalid_choice": "Vista no válida. Usa day o week."},
    )
    date = serializers.DateField(required=False, error_messages=DATE_ERRORS)


class AgendaAppointmentSerializer(serializers.ModelSerializer):
    """One appointment of the facilitator's agenda (HU-15, CA1)."""

    # The facilitator asks for the attendance QR with it (GET attendance/{request_id}/qr/).
    request_id = serializers.IntegerField(source="service_request_id", read_only=True)
    status = serializers.CharField(source="service_request.status")
    topic = serializers.CharField(source="topic.name")
    date = serializers.DateField(source="scheduled_date")
    requester = serializers.CharField(source="service_request.requester.get_full_name")

    class Meta:
        model = AdvisoryAppointment
        fields = [
            "id",
            "request_id",
            "status",
            "topic",
            "date",
            "start_time",
            "end_time",
            "modality",
            "virtual_link",
            "requester",
            "group_size",
        ]


class AgendaResponseSerializer(serializers.Serializer):
    """Shape of GET /advisories/agenda/ (documentation only)."""

    view = serializers.CharField()
    start = serializers.DateField()
    end = serializers.DateField()
    appointments = AgendaAppointmentSerializer(many=True)


class AppointmentDetailSerializer(AgendaAppointmentSerializer):
    """The appointment with its requester's data and need (HU-15, CA2)."""

    requester_email = serializers.EmailField(source="service_request.requester.email")

    class Meta(AgendaAppointmentSerializer.Meta):
        fields = [
            *AgendaAppointmentSerializer.Meta.fields,
            "requester_email",
            "program",
            "semester",
            "subject",
            "members",
            "need_description",
            "attended",
            "quality_rating",
            "quality_comment",
            "result",
        ]


class RecordAppointmentSerializer(serializers.Serializer):
    attended = serializers.BooleanField(
        help_text="true = asistió; false = inasistencia.",
        error_messages={"required": "Indica si la persona asistió."},
    )
    result = serializers.CharField(required=False, allow_blank=True, max_length=4000)


class RateAppointmentSerializer(serializers.Serializer):
    quality_rating = serializers.IntegerField(
        min_value=1,
        max_value=5,
        help_text="Calificación de la calidad de la asesoría, de 1 a 5.",
        error_messages={"required": "Califica la asesoría de 1 a 5."},
    )
    comment = serializers.CharField(required=False, allow_blank=True, max_length=1000)
