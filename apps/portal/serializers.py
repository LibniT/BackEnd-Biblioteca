from rest_framework import serializers

from .models import Service, ServiceCategory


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
