from django.utils import timezone
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from .models import Content, ContentKind, ContentStatus, Service, ServiceCategory


class ServiceSummarySerializer(serializers.ModelSerializer):
    """Card of a service in the portal list."""

    is_available = serializers.BooleanField(
        source="is_active",
        read_only=True,
        help_text="False = servicio temporalmente inactivo: mostrarlo deshabilitado.",
    )

    class Meta:
        model = Service
        fields = [
            "name",
            "slug",
            "summary",
            "is_available",
            "requires_authentication",
            "access_url",
        ]


class ServiceCategoryWithServicesSerializer(serializers.ModelSerializer):
    services = ServiceSummarySerializer(source="published_services", many=True, read_only=True)

    class Meta:
        model = ServiceCategory
        fields = ["name", "slug", "description", "services"]


class ServiceListResponseSerializer(serializers.Serializer):
    """Shape of GET /api/v1/portal/services/ (documentation only)."""

    message = serializers.CharField(
        allow_null=True,
        help_text="Mensaje informativo cuando no hay servicios publicados; null si los hay.",
    )
    categories = ServiceCategoryWithServicesSerializer(many=True)


class ServiceCategoryBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceCategory
        fields = ["name", "slug"]


class ServiceDetailSerializer(serializers.ModelSerializer):
    category = ServiceCategoryBriefSerializer(read_only=True)
    is_available = serializers.BooleanField(source="is_active", read_only=True)

    class Meta:
        model = Service
        fields = [
            "name",
            "slug",
            "category",
            "summary",
            "description",
            "target_audience",
            "request_method",
            "schedule",
            "is_available",
            "requires_authentication",
            "access_url",
        ]


class KohaOpacStatusSerializer(serializers.Serializer):
    """Shape of GET /api/v1/portal/koha-opac/ (documentation only)."""

    url = serializers.URLField(
        allow_null=True,
        help_text="URL del catálogo OPAC de Koha; null si no está configurada.",
    )
    available = serializers.BooleanField(
        help_text="True si el OPAC respondió a la verificación; false si no está disponible.",
    )
    message = serializers.CharField(
        allow_null=True,
        help_text="Mensaje de indisponibilidad temporal del catálogo; null si está disponible.",
    )


# --- Portal contents (HU-04) -----------------------------------------------------------


class ContentSerializer(serializers.ModelSerializer):
    """Public view of a published notice, news item or informative page."""

    content_type_display = serializers.CharField(source="get_content_type_display", read_only=True)

    class Meta:
        model = Content
        fields = ["content_type", "content_type_display", "title", "slug", "body", "published_at"]


class ContentWriteSerializer(serializers.ModelSerializer):
    """Create and edit contents from the administration (HU-04, CA1 and CA3).

    Saving with `status=PUBLISHED` and no `published_at` stamps the current date, so a
    content created or edited as published is visible in the portal right away.
    """

    class Meta:
        model = Content
        fields = [
            "id",
            "content_type",
            "title",
            "slug",
            "body",
            "status",
            "published_at",
            "order",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by", "updated_by", "created_at", "updated_at"]
        extra_kwargs = {
            "content_type": {
                "error_messages": {
                    "required": "El tipo de contenido es obligatorio.",
                    "null": "El tipo de contenido es obligatorio.",
                    "invalid_choice": (
                        "Tipo de contenido no válido. Usa: " + ", ".join(ContentKind.values) + "."
                    ),
                }
            },
            "title": {
                "error_messages": {
                    "required": "El título es obligatorio.",
                    "null": "El título es obligatorio.",
                    "blank": "El título no puede estar vacío.",
                    "max_length": "El título no puede superar {max_length} caracteres.",
                }
            },
            "slug": {
                "validators": [
                    UniqueValidator(
                        queryset=Content.objects.all(),
                        message="Ya existe un contenido con este slug.",
                    )
                ],
                "error_messages": {
                    "required": "El slug es obligatorio.",
                    "null": "El slug es obligatorio.",
                    "blank": "El slug no puede estar vacío.",
                    "max_length": "El slug no puede superar {max_length} caracteres.",
                    "invalid": (
                        "El slug solo puede contener letras, números, guiones y guiones bajos."
                    ),
                },
            },
            "body": {
                "error_messages": {
                    "required": "El contenido es obligatorio.",
                    "null": "El contenido es obligatorio.",
                    "blank": "El contenido no puede estar vacío.",
                }
            },
            "status": {
                "error_messages": {
                    "invalid_choice": (
                        "Estado no válido. Usa: " + ", ".join(ContentStatus.values) + "."
                    ),
                }
            },
            "published_at": {
                "error_messages": {"invalid": "La fecha de publicación no es válida."}
            },
            "order": {
                "error_messages": {
                    "invalid": "El orden debe ser un número entero.",
                    "min_value": "El orden no puede ser negativo.",
                    "max_value": "El orden no puede ser mayor que {max_value}.",
                }
            },
        }

    def validate(self, attrs):
        instance = self.instance
        status = attrs.get("status", instance.status if instance else ContentStatus.DRAFT)
        published_at = attrs.get("published_at", instance.published_at if instance else None)
        if status == ContentStatus.PUBLISHED and published_at is None:
            attrs["published_at"] = timezone.now()
        return attrs


class ContentReorderItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(
        min_value=1,
        error_messages={
            "required": "El id del contenido es obligatorio.",
            "invalid": "El id debe ser un número entero.",
            "min_value": "El id debe ser un número entero positivo.",
        },
    )
    order = serializers.IntegerField(
        min_value=0,
        max_value=32767,
        error_messages={
            "required": "El orden es obligatorio.",
            "invalid": "El orden debe ser un número entero.",
            "min_value": "El orden no puede ser negativo.",
            "max_value": "El orden no puede ser mayor que {max_value}.",
        },
    )


class ContentReorderSerializer(serializers.Serializer):
    """Body of POST /api/v1/portal/manage/contents/reorder/ (HU-04, CA4)."""

    items = ContentReorderItemSerializer(
        many=True,
        allow_empty=False,
        error_messages={
            "required": "Envía la lista de contenidos a reordenar en `items`.",
            "not_a_list": "`items` debe ser una lista de objetos {{id, order}}.",
            "empty": "La lista de contenidos a reordenar no puede estar vacía.",
        },
    )

    def validate_items(self, items):
        ids = [item["id"] for item in items]
        duplicated = sorted({pk for pk in ids if ids.count(pk) > 1})
        if duplicated:
            raise serializers.ValidationError(
                f"Hay contenidos repetidos en la lista: {', '.join(map(str, duplicated))}."
            )
        existing = set(Content.objects.filter(pk__in=ids).values_list("pk", flat=True))
        missing = [pk for pk in ids if pk not in existing]
        if missing:
            raise serializers.ValidationError(
                f"No existen contenidos con id: {', '.join(map(str, missing))}."
            )
        return items
