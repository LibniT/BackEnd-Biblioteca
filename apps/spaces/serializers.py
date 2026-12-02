"""Serializers of the spaces module: catalog (HU-16), availability (HU-17),
reservations (HU-18), their management by the staff (HU-19) and blocks (HU-20)."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from apps.core.models import (
    REJECT_CATEGORIES,
    STAFF_CANCEL_CATEGORIES,
    RequestStatus,
    ServiceRequestHistory,
    User,
)
from apps.core.serializers import (
    REQUESTER_FIELDS,
    RequesterDataSerializer,
    accept_terms_field,
    reason_category_field,
)
from apps.core.uploads import image_error_messages, validate_image

from .models import (
    Space,
    SpaceBlock,
    SpaceKind,
    SpaceLocation,
    SpaceReservation,
    SpaceSchedule,
    SpaceStatus,
    SupportResource,
)

TIME_ERRORS = {
    "invalid": "La hora no es válida. Usa el formato HH:MM.",
    "null": "La hora es obligatoria.",
}


# --- Opening hours ---------------------------------------------------------------------


class SpaceScheduleSerializer(serializers.ModelSerializer):
    """One opening range of a space for one weekday (0 = Monday … 6 = Sunday).

    A weekday can have several ranges, but two active ranges of the same space and
    day cannot overlap. The space comes from the URL, not from the body.
    """

    day_of_week_display = serializers.CharField(source="get_day_of_week_display", read_only=True)

    class Meta:
        model = SpaceSchedule
        fields = [
            "id",
            "day_of_week",
            "day_of_week_display",
            "start_time",
            "end_time",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The unique (space, day_of_week, start_time) constraint is checked in validate().
        validators = []
        extra_kwargs = {
            "day_of_week": {
                "error_messages": {
                    "required": "El día de la semana es obligatorio.",
                    "null": "El día de la semana es obligatorio.",
                    "invalid_choice": "Día no válido. Usa un número de 0 (lunes) a 6 (domingo).",
                }
            },
            "start_time": {
                "error_messages": {**TIME_ERRORS, "required": "La hora de apertura es obligatoria."}
            },
            "end_time": {
                "error_messages": {**TIME_ERRORS, "required": "La hora de cierre es obligatoria."}
            },
        }

    def validate(self, attrs):
        space = self.context["space"]
        instance = self.instance
        day = attrs.get("day_of_week", getattr(instance, "day_of_week", None))
        start = attrs.get("start_time", getattr(instance, "start_time", None))
        end = attrs.get("end_time", getattr(instance, "end_time", None))
        is_active = attrs.get("is_active", getattr(instance, "is_active", True))

        if end <= start:
            raise serializers.ValidationError(
                {"end_time": ["La hora de cierre debe ser posterior a la hora de apertura."]}
            )

        same_day = SpaceSchedule.objects.filter(space=space, day_of_week=day)
        if instance is not None:
            same_day = same_day.exclude(pk=instance.pk)
        if same_day.filter(start_time=start).exists():
            raise serializers.ValidationError(
                {"start_time": ["Este espacio ya tiene un horario ese día que empieza a esa hora."]}
            )
        if is_active:
            overlapping = (
                same_day.filter(is_active=True, start_time__lt=end, end_time__gt=start)
                .order_by("start_time")
                .first()
            )
            if overlapping is not None:
                raise serializers.ValidationError(
                    {
                        "start_time": [
                            "El horario se cruza con otro del mismo día "
                            f"({overlapping.start_time:%H:%M}-{overlapping.end_time:%H:%M})."
                        ]
                    }
                )
        return attrs


class SpaceScheduleBriefSerializer(serializers.ModelSerializer):
    day_of_week_display = serializers.CharField(source="get_day_of_week_display", read_only=True)

    class Meta:
        model = SpaceSchedule
        fields = ["day_of_week", "day_of_week_display", "start_time", "end_time"]


# --- Spaces ----------------------------------------------------------------------------


class PublicSpaceSerializer(serializers.ModelSerializer):
    """A space as the public catalog shows it: only active opening hours, no admin data."""

    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    location_display = serializers.CharField(source="get_location_display", read_only=True)
    schedules = SpaceScheduleBriefSerializer(source="active_schedules", many=True, read_only=True)

    class Meta:
        model = Space
        fields = [
            "id",
            "name",
            "description",
            "kind",
            "kind_display",
            "location",
            "location_display",
            "capacity",
            "photo",
            "schedules",
        ]


class PublicSpaceListResponseSerializer(serializers.Serializer):
    """Shape of GET /api/v1/spaces/ (documentation only)."""

    message = serializers.CharField(
        allow_null=True,
        help_text="Mensaje informativo cuando no hay espacios activos; null si los hay.",
    )
    spaces = PublicSpaceSerializer(many=True)


class SpaceWriteSerializer(serializers.ModelSerializer):
    """Create and edit spaces from the administration (HU-16, CA1 and CA2).

    The status is read-only here: it changes through POST …/manage/<id>/status/, so
    the warning about future reservations (HU-16, CA3) lives in one place. Send the
    photo as multipart/form-data; `photo: null` (or an empty value) removes it.
    """

    status_display = serializers.CharField(source="get_status_display", read_only=True)
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    location_display = serializers.CharField(source="get_location_display", read_only=True)
    schedules = SpaceScheduleSerializer(many=True, read_only=True)

    class Meta:
        model = Space
        fields = [
            "id",
            "name",
            "description",
            "kind",
            "kind_display",
            "location",
            "location_display",
            "capacity",
            "photo",
            "status",
            "status_display",
            "schedules",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "status", "created_at", "updated_at"]
        extra_kwargs = {
            "name": {
                "validators": [
                    UniqueValidator(
                        queryset=Space.objects.all(),
                        message="Ya existe un espacio con este nombre.",
                        lookup="iexact",
                    )
                ],
                "error_messages": {
                    "required": "El nombre del espacio es obligatorio.",
                    "null": "El nombre del espacio es obligatorio.",
                    "blank": "El nombre del espacio no puede estar vacío.",
                    "max_length": "El nombre no puede superar {max_length} caracteres.",
                },
            },
            "capacity": {
                "min_value": 1,
                "error_messages": {
                    "required": "La capacidad es obligatoria.",
                    "null": "La capacidad es obligatoria.",
                    "invalid": "La capacidad debe ser un número entero.",
                    "min_value": "La capacidad debe ser de al menos 1 persona.",
                    "max_value": "La capacidad no puede ser mayor que {max_value}.",
                },
            },
            "kind": {
                "help_text": "Tipo de espacio; vacío si no se ha definido.",
                "error_messages": {
                    "invalid_choice": "Tipo no válido. Usa: " + ", ".join(SpaceKind.values) + "."
                },
            },
            "location": {
                "help_text": "Ubicación del espacio; vacío si no se ha definido.",
                "error_messages": {
                    "invalid_choice": "Ubicación no válida. Usa: "
                    + ", ".join(SpaceLocation.values)
                    + "."
                },
            },
            "photo": {
                "required": False,
                "allow_null": True,
                "error_messages": image_error_messages("La fotografía"),
            },
        }

    def validate_photo(self, photo):
        return validate_image(photo, "La fotografía")


class SpaceStatusSerializer(serializers.Serializer):
    """Body of POST /api/v1/spaces/manage/<id>/status/."""

    status = serializers.ChoiceField(
        choices=SpaceStatus.choices,
        error_messages={
            "required": "Envía el nuevo estado en `status`.",
            "null": "Envía el nuevo estado en `status`.",
            "invalid_choice": "Estado no válido. Usa: " + ", ".join(SpaceStatus.values) + ".",
        },
    )
    confirm = serializers.BooleanField(
        default=False,
        help_text=(
            "true para confirmar el cambio aunque el espacio tenga reservas futuras "
            "(después de ver el aviso 409)."
        ),
        error_messages={"invalid": "`confirm` debe ser true o false."},
    )


class AffectedReservationSerializer(serializers.Serializer):
    """A future reservation listed in the warning before deactivating a space."""

    id = serializers.IntegerField()
    request_id = serializers.IntegerField(source="service_request_id")
    date = serializers.DateField()
    start_time = serializers.TimeField()
    end_time = serializers.TimeField()
    status = serializers.CharField(source="service_request.status")
    status_display = serializers.CharField(source="service_request.get_status_display")
    requester = serializers.CharField(source="service_request.requester.get_full_name")
    requester_email = serializers.EmailField(source="service_request.requester.email")


class SpaceStatusConflictSerializer(serializers.Serializer):
    """Shape of the 409 answer of POST …/manage/<id>/status/ (documentation only)."""

    detail = serializers.CharField()
    reservations = AffectedReservationSerializer(many=True)


# --- Availability (HU-17) --------------------------------------------------------------


class AvailabilityQuerySerializer(serializers.Serializer):
    """Query string of GET /api/v1/spaces/<id>/availability/."""

    view = serializers.ChoiceField(
        choices=[("week", "Semana"), ("month", "Mes")],
        default="week",
        error_messages={"invalid_choice": "Vista no válida. Usa week o month."},
    )
    date = serializers.DateField(
        required=False,
        error_messages={"invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD."},
    )


class AvailabilitySlotSerializer(serializers.Serializer):
    start = serializers.TimeField()
    end = serializers.TimeField()
    state = serializers.ChoiceField(
        choices=[("available", "Disponible"), ("reserved", "Reservado"), ("blocked", "Bloqueado")]
    )


class AvailabilityDaySerializer(serializers.Serializer):
    date = serializers.DateField()
    day_of_week = serializers.IntegerField(help_text="0 = lunes … 6 = domingo")
    is_open = serializers.BooleanField()
    closed_reason = serializers.CharField(
        allow_null=True, help_text="Por qué el espacio no abre ese día; null si abre."
    )
    slots = AvailabilitySlotSerializer(many=True)


class SpaceBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Space
        fields = ["id", "name", "capacity"]


class AvailabilityResponseSerializer(serializers.Serializer):
    """Shape of GET /api/v1/spaces/<id>/availability/ (documentation only)."""

    space = SpaceBriefSerializer()
    view = serializers.CharField()
    start = serializers.DateField()
    end = serializers.DateField()
    days = AvailabilityDaySerializer(many=True)


class SpaceReservationCreateSerializer(RequesterDataSerializer, serializers.ModelSerializer):
    """The reservation form. `additional_requirements` are the notes ("novedades"); the
    requester's data defaults to the profile."""

    space = serializers.PrimaryKeyRelatedField(
        queryset=Space.objects.all(),
        write_only=True,
        required=True,
    )
    date = serializers.DateField()
    start_time = serializers.TimeField()
    end_time = serializers.TimeField()
    purpose = serializers.CharField()
    estimated_attendees = serializers.IntegerField(min_value=1)
    additional_requirements = serializers.CharField(
        required=False, allow_blank=True, max_length=500, help_text="Novedades (opcional)."
    )
    support_resources = serializers.ListField(
        child=serializers.ChoiceField(
            choices=SupportResource.choices,
            error_messages={
                "invalid_choice": "Recurso no válido. Usa: " + ", ".join(SupportResource.values)
            },
        ),
        required=False,
        default=list,
        help_text="Recursos de apoyo; lista vacía = ninguno.",
    )
    accept_terms = accept_terms_field()

    class Meta:
        model = SpaceReservation
        fields = [
            "id",
            "space",
            "date",
            "start_time",
            "end_time",
            "purpose",
            "estimated_attendees",
            "additional_requirements",
            "support_resources",
            *REQUESTER_FIELDS,
            "accept_terms",
        ]

    def validate_support_resources(self, value):
        return list(dict.fromkeys(value))  # without repeats, in the order given

    def validate(self, attrs):
        if attrs["start_time"] >= attrs["end_time"]:
            raise serializers.ValidationError(
                {"start_time": "La hora de inicio debe ser anterior a la hora de fin."}
            )
        return self.fill_requester_data(attrs)


class SpaceReservationSerializer(serializers.ModelSerializer):
    """Output de una reserva de espacio recién creada."""

    status = serializers.CharField(source="service_request.status", read_only=True)
    status_display = serializers.CharField(
        source="service_request.get_status_display", read_only=True
    )
    request_id = serializers.IntegerField(source="service_request.id", read_only=True)
    space_name = serializers.CharField(source="space.name", read_only=True)

    class Meta:
        model = SpaceReservation
        fields = [
            "id",
            "request_id",
            "status",
            "status_display",
            "space",
            "space_name",
            "date",
            "start_time",
            "end_time",
            "purpose",
            "estimated_attendees",
            "additional_requirements",
            "support_resources",
            *REQUESTER_FIELDS,
        ]


# --- Reservation management (HU-19) ----------------------------------------------------

DATE_ERRORS = {
    "invalid": "La fecha no es válida. Usa el formato AAAA-MM-DD.",
    "null": "La fecha es obligatoria.",
}
ACTIVE_SPACE_ERRORS = {
    "required": "El espacio es obligatorio.",
    "null": "El espacio es obligatorio.",
    "does_not_exist": "El espacio no existe o no está activo.",
    "incorrect_type": "El espacio debe ser el id numérico del espacio.",
}
ATTENDEES_ERRORS = {
    "required": "El número de asistentes es obligatorio.",
    "null": "El número de asistentes es obligatorio.",
    "invalid": "El número de asistentes debe ser un número entero.",
    "min_value": "Debe asistir al menos 1 persona.",
    "max_value": "El número de asistentes no puede ser mayor que {max_value}.",
}
PURPOSE_ERRORS = {
    "required": "El propósito de la reserva es obligatorio.",
    "null": "El propósito de la reserva es obligatorio.",
    "blank": "El propósito de la reserva no puede estar vacío.",
}
END_BEFORE_START_MESSAGE = "La hora de fin debe ser posterior a la hora de inicio."


def _active_space_field(**kwargs):
    return serializers.PrimaryKeyRelatedField(
        queryset=Space.objects.filter(status=SpaceStatus.ACTIVE),
        error_messages=ACTIVE_SPACE_ERRORS,
        **kwargs,
    )


class SpacePeriodQuerySerializer(serializers.Serializer):
    """Query string of GET /api/v1/spaces/blocks/: a space and a date range."""

    space = serializers.IntegerField(
        required=False,
        min_value=1,
        error_messages={
            "invalid": "El espacio debe ser el id numérico del espacio.",
            "min_value": "El espacio debe ser el id numérico del espacio.",
        },
    )
    date_from = serializers.DateField(required=False, error_messages=DATE_ERRORS)
    date_to = serializers.DateField(required=False, error_messages=DATE_ERRORS)

    def validate(self, attrs):
        date_from, date_to = attrs.get("date_from"), attrs.get("date_to")
        if date_from and date_to and date_from > date_to:
            raise serializers.ValidationError(
                {"date_to": ["La fecha final no puede ser anterior a la fecha inicial."]}
            )
        return attrs


class ReservationInboxQuerySerializer(SpacePeriodQuerySerializer):
    """Query string of GET /api/v1/spaces/manage/reservations/."""

    status = serializers.ChoiceField(
        choices=RequestStatus.choices,
        required=False,
        error_messages={
            "invalid_choice": "Estado no válido. Usa: " + ", ".join(RequestStatus.values) + "."
        },
    )
    search = serializers.CharField(required=False, allow_blank=True)


class RequesterSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="get_full_name", read_only=True)

    class Meta:
        model = User
        fields = ["id", "full_name", "email", "institutional_id"]


class ReservationInboxSerializer(serializers.ModelSerializer):
    """A reservation as the staff inbox lists it."""

    request_id = serializers.IntegerField(source="service_request_id", read_only=True)
    status = serializers.CharField(source="service_request.status", read_only=True)
    status_display = serializers.CharField(
        source="service_request.get_status_display", read_only=True
    )
    space = SpaceBriefSerializer(read_only=True)
    requester = RequesterSerializer(source="service_request.requester", read_only=True)
    created_at = serializers.DateTimeField(source="service_request.created_at", read_only=True)

    class Meta:
        model = SpaceReservation
        fields = [
            "id",
            "request_id",
            "status",
            "status_display",
            "space",
            "date",
            "start_time",
            "end_time",
            "purpose",
            "estimated_attendees",
            "requester",
            "created_at",
        ]


class ReservationHistorySerializer(serializers.ModelSerializer):
    # Plain strings (read only): RequestStatus already has an enum in the schema.
    previous_status = serializers.CharField(read_only=True)
    new_status = serializers.CharField(read_only=True)
    previous_status_display = serializers.CharField(
        source="get_previous_status_display", read_only=True
    )
    new_status_display = serializers.CharField(source="get_new_status_display", read_only=True)
    changed_by = serializers.SerializerMethodField(
        help_text="Correo de quien hizo el cambio; null si lo hizo el sistema."
    )
    changed_by_name = serializers.SerializerMethodField(
        help_text="Nombre completo de quien hizo el cambio; null si lo hizo el sistema."
    )

    class Meta:
        model = ServiceRequestHistory
        fields = [
            "previous_status",
            "previous_status_display",
            "new_status",
            "new_status_display",
            "changed_by",
            "changed_by_name",
            "reason",
            "created_at",
        ]

    def get_changed_by(self, entry) -> str | None:
        return entry.changed_by.email if entry.changed_by else None

    def get_changed_by_name(self, entry) -> str | None:
        return entry.changed_by.get_full_name() if entry.changed_by else None


class ReservationDetailSerializer(ReservationInboxSerializer):
    """A reservation with who registered it and its full status history."""

    created_by = serializers.SerializerMethodField(
        help_text="Correo del personal que la registró en nombre del solicitante; null si la "
        "creó el propio solicitante."
    )
    closed_at = serializers.DateTimeField(source="service_request.closed_at", read_only=True)
    history = ReservationHistorySerializer(
        source="service_request.history", many=True, read_only=True
    )

    class Meta(ReservationInboxSerializer.Meta):
        fields = [
            *ReservationInboxSerializer.Meta.fields,
            "additional_requirements",
            "support_resources",
            *REQUESTER_FIELDS,
            "created_by",
            "closed_at",
            "history",
        ]

    def get_created_by(self, reservation) -> str | None:
        created_by = reservation.service_request.created_by
        return created_by.email if created_by else None


class ReservationActionSerializer(serializers.Serializer):
    """Body of approve / reject / cancel.

    The reason is optional to approve and mandatory to reject or cancel; the services
    enforce it, so the rule holds wherever they are called from.
    """

    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Motivo de la decisión. Obligatorio para rechazar y cancelar.",
        error_messages={
            "invalid": "El motivo debe ser un texto.",
            "null": "El motivo debe ser un texto.",
        },
    )


class ReservationModifySerializer(serializers.Serializer):
    """Body of PATCH /api/v1/spaces/manage/reservations/<id>/ (partial).

    Send only what changes. Needs the reservation in context["reservation"] to check
    the hours against the values that are not sent.
    """

    space = _active_space_field(required=False)
    date = serializers.DateField(required=False, error_messages=DATE_ERRORS)
    start_time = serializers.TimeField(required=False, error_messages=TIME_ERRORS)
    end_time = serializers.TimeField(required=False, error_messages=TIME_ERRORS)
    purpose = serializers.CharField(required=False, error_messages=PURPOSE_ERRORS)
    estimated_attendees = serializers.IntegerField(
        required=False, min_value=1, max_value=32767, error_messages=ATTENDEES_ERRORS
    )
    additional_requirements = serializers.CharField(required=False, allow_blank=True)
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True,
        help_text="Motivo del cambio (opcional); se guarda en el historial.",
    )

    def validate(self, attrs):
        changes = {key: value for key, value in attrs.items() if key != "reason"}
        if not changes:
            raise serializers.ValidationError(
                {"detail": ["Envía al menos un dato de la reserva para modificar."]}
            )
        reservation = self.context["reservation"]
        start = attrs.get("start_time", reservation.start_time)
        end = attrs.get("end_time", reservation.end_time)
        if end <= start:
            raise serializers.ValidationError({"end_time": [END_BEFORE_START_MESSAGE]})
        return attrs


class ReservationCreateForThirdPartySerializer(serializers.Serializer):
    """Body of POST /api/v1/spaces/manage/reservations/: the staff reserves for someone.

    `requester_email` must belong to an active user; validated_data["requester"] is
    that user.
    """

    requester_email = serializers.EmailField(
        error_messages={
            "required": "El correo del solicitante es obligatorio.",
            "null": "El correo del solicitante es obligatorio.",
            "blank": "El correo del solicitante es obligatorio.",
            "invalid": "El correo del solicitante no es válido.",
        }
    )
    space = _active_space_field()
    date = serializers.DateField(
        error_messages={**DATE_ERRORS, "required": "La fecha es obligatoria."}
    )
    start_time = serializers.TimeField(
        error_messages={**TIME_ERRORS, "required": "La hora de inicio es obligatoria."}
    )
    end_time = serializers.TimeField(
        error_messages={**TIME_ERRORS, "required": "La hora de fin es obligatoria."}
    )
    purpose = serializers.CharField(error_messages=PURPOSE_ERRORS)
    estimated_attendees = serializers.IntegerField(
        min_value=1, max_value=32767, error_messages=ATTENDEES_ERRORS
    )
    additional_requirements = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        requester = User.objects.filter(
            email__iexact=attrs["requester_email"], is_active=True
        ).first()
        if requester is None:
            raise serializers.ValidationError(
                {"requester_email": ["No existe un usuario activo con ese correo."]}
            )
        if attrs["end_time"] <= attrs["start_time"]:
            raise serializers.ValidationError({"end_time": [END_BEFORE_START_MESSAGE]})
        attrs["requester"] = requester
        return attrs


class ReservationErrorSerializer(serializers.Serializer):
    """Shape of the 400, 403 and 409 (conflict) answers, as in HU-18 (documentation only)."""

    detail = serializers.CharField()
    error_code = serializers.ChoiceField(
        choices=[
            "TOO_SOON",
            "USER_TYPE_NOT_ALLOWED",
            "SCHEDULE_CONFLICT",
            "SPACE_INACTIVE",
            "PAST_DATE",
            "OUT_OF_SCHEDULE",
        ]
    )
    alternative_slots = serializers.ListField(
        child=serializers.DictField(child=serializers.CharField()),
        required=False,
        help_text="Hasta 3 franjas libres del mismo día (solo en 409).",
    )


# --- Blocks (HU-20) --------------------------------------------------------------------


class SpaceBlockCreateSerializer(serializers.Serializer):
    """Body of POST /api/v1/spaces/blocks/.

    Without hours the block covers the whole days of the range; with hours, only that
    time on each day. `confirm` applies it even if it cancels reservations.
    """

    space = _active_space_field()
    start_date = serializers.DateField(
        error_messages={**DATE_ERRORS, "required": "La fecha de inicio es obligatoria."}
    )
    end_date = serializers.DateField(
        error_messages={**DATE_ERRORS, "required": "La fecha de fin es obligatoria."}
    )
    start_time = serializers.TimeField(
        required=False,
        allow_null=True,
        default=None,
        help_text="Opcional. Sin horas, el bloqueo cubre los días completos.",
        error_messages=TIME_ERRORS,
    )
    end_time = serializers.TimeField(
        required=False,
        allow_null=True,
        default=None,
        help_text="Opcional. Si se envía, también va start_time.",
        error_messages=TIME_ERRORS,
    )
    reason = serializers.CharField(
        error_messages={
            "required": "El motivo del bloqueo es obligatorio.",
            "null": "El motivo del bloqueo es obligatorio.",
            "blank": "El motivo del bloqueo es obligatorio.",
            "invalid": "El motivo debe ser un texto.",
        }
    )
    confirm = serializers.BooleanField(
        default=False,
        help_text=(
            "true para aplicar el bloqueo aunque afecte reservas, que se cancelan "
            "(después de ver el aviso 409)."
        ),
        error_messages={"invalid": "`confirm` debe ser true o false."},
    )

    def validate(self, attrs):
        if attrs["end_date"] < attrs["start_date"]:
            raise serializers.ValidationError(
                {"end_date": ["La fecha de fin no puede ser anterior a la fecha de inicio."]}
            )
        start, end = attrs["start_time"], attrs["end_time"]
        if (start is None) != (end is None):
            missing = "end_time" if end is None else "start_time"
            raise serializers.ValidationError(
                {
                    missing: [
                        "Envía la hora de inicio y la de fin, o ninguna para bloquear "
                        "los días completos."
                    ]
                }
            )
        if start is not None and end <= start:
            raise serializers.ValidationError({"end_time": [END_BEFORE_START_MESSAGE]})
        return attrs


class SpaceBlockSerializer(serializers.ModelSerializer):
    """A block. Just created, it also lists the reservations it cancelled."""

    space = SpaceBriefSerializer(read_only=True)
    created_by = serializers.SerializerMethodField(help_text="Correo de quien creó el bloqueo.")
    cancelled_by = serializers.SerializerMethodField(
        help_text="Correo de quien quitó el bloqueo; null si sigue vigente."
    )
    cancelled_reservations = serializers.SerializerMethodField(
        help_text=(
            "Reservas canceladas al crear el bloqueo; vacío si no afectó ninguna o en el listado."
        )
    )

    class Meta:
        model = SpaceBlock
        fields = [
            "id",
            "space",
            "start_date",
            "end_date",
            "start_time",
            "end_time",
            "reason",
            "created_by",
            "created_at",
            "cancelled_at",
            "cancel_reason",
            "cancelled_by",
            "cancelled_reservations",
        ]

    def get_created_by(self, block) -> str | None:
        return block.created_by.email if block.created_by else None

    def get_cancelled_by(self, block) -> str | None:
        if block.cancelled_at is None or block.updated_by is None:
            return None
        return block.updated_by.email

    @extend_schema_field(AffectedReservationSerializer(many=True))
    def get_cancelled_reservations(self, block):
        return AffectedReservationSerializer(
            self.context.get("cancelled_reservations", []), many=True
        ).data


class SpaceBlockConflictSerializer(serializers.Serializer):
    """Shape of the 409 answer of POST /api/v1/spaces/blocks/ (documentation only)."""

    detail = serializers.CharField()
    confirm_required = serializers.BooleanField()
    affected_reservations = AffectedReservationSerializer(many=True)


class ReservationRejectSerializer(ReservationActionSerializer):
    reason_category = reason_category_field(REJECT_CATEGORIES)


class ReservationStaffCancelSerializer(ReservationActionSerializer):
    reason_category = reason_category_field(STAFF_CANCEL_CATEGORIES)
