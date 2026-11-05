"""Serializers of the automatic e-mail texts (RF-28 / HU-28)."""

from string import Formatter

from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from apps.core.models import RequestType

from .models import EventType, Notification, NotificationTemplate

BROKEN_PLACEHOLDER_MESSAGE = (
    "Las variables se escriben entre llaves, p. ej. {first_name}. Revisa que cada «{» "
    "tenga su «}» y que el nombre de la variable no esté vacío; para escribir una llave "
    "literal usa «{{» o «}}»."
)


def _check_placeholders(text: str) -> str:
    """The text must be a valid str.format template with named placeholders only."""
    try:
        fields = [field for _, field, _, _ in Formatter().parse(text) if field is not None]
    except ValueError as exc:
        raise serializers.ValidationError(BROKEN_PLACEHOLDER_MESSAGE) from exc
    if any(not field or field.isdigit() for field in fields):
        raise serializers.ValidationError(BROKEN_PLACEHOLDER_MESSAGE)
    return text


class NotificationTemplateSerializer(serializers.ModelSerializer):
    """Subject and body of an automatic e-mail for one event (and optionally one service).

    Without `request_type` the template applies to every service; a template for a
    specific service wins over the generic one.
    """

    event_type_display = serializers.CharField(source="get_event_type_display", read_only=True)
    request_type_display = serializers.CharField(source="get_request_type_display", read_only=True)

    class Meta:
        model = NotificationTemplate
        fields = [
            "id",
            "name",
            "event_type",
            "event_type_display",
            "request_type",
            "request_type_display",
            "subject",
            "body",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The unique (event_type, request_type) constraint is checked in validate().
        validators = []
        extra_kwargs = {
            "name": {
                "validators": [
                    UniqueValidator(
                        queryset=NotificationTemplate.objects.all(),
                        message="Ya existe una plantilla con este nombre.",
                    )
                ],
                "error_messages": {
                    "required": "El nombre de la plantilla es obligatorio.",
                    "null": "El nombre de la plantilla es obligatorio.",
                    "blank": "El nombre de la plantilla no puede estar vacío.",
                    "max_length": "El nombre no puede superar {max_length} caracteres.",
                },
            },
            "event_type": {
                "error_messages": {
                    "required": "El evento es obligatorio.",
                    "null": "El evento es obligatorio.",
                    "invalid_choice": (
                        "Evento no válido. Usa: " + ", ".join(EventType.values) + "."
                    ),
                }
            },
            "request_type": {
                "error_messages": {
                    "invalid_choice": (
                        "Tipo de solicitud no válido. Usa: "
                        + ", ".join(RequestType.values)
                        + ", o déjalo vacío para todos los servicios."
                    ),
                }
            },
            "subject": {
                "error_messages": {
                    "required": "El asunto es obligatorio.",
                    "null": "El asunto es obligatorio.",
                    "blank": "El asunto no puede estar vacío.",
                    "max_length": "El asunto no puede superar {max_length} caracteres.",
                }
            },
            "body": {
                "error_messages": {
                    "required": "El cuerpo del mensaje es obligatorio.",
                    "null": "El cuerpo del mensaje es obligatorio.",
                    "blank": "El cuerpo del mensaje no puede estar vacío.",
                }
            },
        }

    def validate_subject(self, subject):
        return _check_placeholders(subject)

    def validate_body(self, body):
        return _check_placeholders(body)

    def validate(self, attrs):
        event_type = attrs.get("event_type", getattr(self.instance, "event_type", None))
        request_type = attrs.get("request_type", getattr(self.instance, "request_type", ""))
        duplicated = NotificationTemplate.objects.filter(
            event_type=event_type, request_type=request_type
        )
        if self.instance is not None:
            duplicated = duplicated.exclude(pk=self.instance.pk)
        if duplicated.exists():
            raise serializers.ValidationError(
                {
                    "event_type": [
                        "Ya existe una plantilla para este evento y tipo de solicitud; "
                        "edítala en lugar de crear otra."
                    ]
                }
            )
        return attrs


class MyNotificationSerializer(serializers.ModelSerializer):
    """One notification in the user's bell: what was e-mailed to them, and when."""

    event_label = serializers.CharField(source="get_event_type_display")
    request_id = serializers.IntegerField(source="service_request_id", allow_null=True)
    request_type = serializers.CharField(
        source="service_request.request_type",
        allow_null=True,
        default=None,
        help_text="Servicio de la solicitud (TRAINING, ADVISORY, SPACE_RESERVATION, "
        "TABLET_LOAN); null si el aviso no es de una solicitud.",
    )
    status_display = serializers.CharField(source="get_status_display")
    is_read = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            "id",
            "event_type",
            "event_label",
            "subject",
            "body",
            "request_id",
            "request_type",
            "status",
            "status_display",
            "sent_at",
            "created_at",
            "read_at",
            "is_read",
        ]

    def get_is_read(self, notification) -> bool:
        return notification.read_at is not None


class MyNotificationQuerySerializer(serializers.Serializer):
    unread = serializers.BooleanField(
        required=False, default=False, help_text="true: solo las no leídas."
    )
