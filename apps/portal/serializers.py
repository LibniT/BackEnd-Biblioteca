from urllib.parse import urlsplit

from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from apps.core.uploads import image_error_messages, validate_image

from .models import (
    MAX_PUBLISHED_HOME_PHOTOS,
    AcademicResource,
    Content,
    ContentKind,
    ContentStatus,
    Guide,
    HomePhoto,
    ResourceCategory,
    Service,
    ServiceCategory,
)

ORDER_ERRORS = {
    "invalid": "El orden debe ser un número entero.",
    "min_value": "El orden no puede ser negativo.",
    "max_value": "El orden no puede ser mayor que {max_value}.",
}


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
    staff_url = serializers.URLField(
        allow_null=True,
        help_text="Ingreso de Koha para el personal de la biblioteca; null si no está configurado.",
    )
    message = serializers.CharField(
        allow_null=True,
        help_text="Mensaje de indisponibilidad temporal del catálogo; null si está disponible.",
    )


class SelfArchiveGuideSerializer(serializers.Serializer):
    title = serializers.CharField()
    body = serializers.CharField(help_text="Procedimiento, requisitos, formatos y metadatos.")
    published_at = serializers.DateTimeField(allow_null=True)
    updated_at = serializers.DateTimeField()


class SelfArchiveSerializer(serializers.Serializer):
    """Shape of GET /api/v1/portal/self-archive/ (documentation only)."""

    guide = SelfArchiveGuideSerializer(allow_null=True, help_text="null si no está publicada.")
    repository_url = serializers.URLField(
        allow_null=True, help_text="URL del depósito; null si aún no está configurada."
    )
    message = serializers.CharField(
        allow_null=True, help_text="Aviso cuando la guía no está publicada; null si lo está."
    )


class RepositoryStatusSerializer(serializers.Serializer):
    """Shape of GET /api/v1/portal/self-archive/repository-status/ (documentation only)."""

    url = serializers.URLField(allow_null=True)
    available = serializers.BooleanField()
    message = serializers.CharField(allow_null=True)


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


# --- Academic resources (HU-03) --------------------------------------------------------


class PublicResourceSerializer(serializers.ModelSerializer):
    """A subscribed database or institutional resource as the portal shows it.

    Resources that require authentication only give their `url` to a logged-in user;
    anonymous visitors get `url: null` and the frontend sends them to log in first.
    """

    url = serializers.SerializerMethodField(
        help_text=(
            "Enlace externo del recurso. null si `requires_authentication` es true y la "
            "petición no tiene sesión iniciada."
        )
    )

    class Meta:
        model = AcademicResource
        fields = ["id", "name", "description", "url", "requires_authentication"]

    def get_url(self, resource: AcademicResource) -> str | None:
        request = self.context.get("request")
        is_authenticated = bool(request and request.user and request.user.is_authenticated)
        if resource.requires_authentication and not is_authenticated:
            return None
        return resource.url


class ResourceCategoryWithResourcesSerializer(serializers.ModelSerializer):
    resources = PublicResourceSerializer(source="active_resources", many=True, read_only=True)

    class Meta:
        model = ResourceCategory
        fields = ["id", "name", "description", "resources"]


class ResourceListResponseSerializer(serializers.Serializer):
    """Shape of GET /api/v1/portal/resources/ (documentation only)."""

    message = serializers.CharField(
        allow_null=True,
        help_text="Mensaje informativo cuando no hay recursos disponibles; null si los hay.",
    )
    categories = ResourceCategoryWithResourcesSerializer(many=True)


class ResourceCategoryWriteSerializer(serializers.ModelSerializer):
    """Create and edit resource categories from the administration (HU-03)."""

    class Meta:
        model = ResourceCategory
        fields = ["id", "name", "description", "order", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "name": {
                "validators": [
                    UniqueValidator(
                        queryset=ResourceCategory.objects.all(),
                        message="Ya existe una categoría con este nombre.",
                    )
                ],
                "error_messages": {
                    "required": "El nombre de la categoría es obligatorio.",
                    "null": "El nombre de la categoría es obligatorio.",
                    "blank": "El nombre de la categoría no puede estar vacío.",
                    "max_length": "El nombre no puede superar {max_length} caracteres.",
                },
            },
            "order": {"error_messages": ORDER_ERRORS},
        }


class AcademicResourceWriteSerializer(serializers.ModelSerializer):
    """Create and edit academic resources from the administration (HU-03).

    `is_active: false` hides the resource from the portal without deleting it.
    """

    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = AcademicResource
        fields = [
            "id",
            "category",
            "category_name",
            "name",
            "description",
            "url",
            "requires_authentication",
            "is_active",
            "order",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The unique (category, name) constraint is checked in validate() in Spanish.
        validators = []
        extra_kwargs = {
            "category": {
                "error_messages": {
                    "required": "La categoría es obligatoria.",
                    "null": "La categoría es obligatoria.",
                    "does_not_exist": "La categoría no existe.",
                    "incorrect_type": "La categoría debe indicarse con su id numérico.",
                }
            },
            "name": {
                "error_messages": {
                    "required": "El nombre del recurso es obligatorio.",
                    "null": "El nombre del recurso es obligatorio.",
                    "blank": "El nombre del recurso no puede estar vacío.",
                    "max_length": "El nombre no puede superar {max_length} caracteres.",
                }
            },
            "url": {
                "error_messages": {
                    "required": "El enlace del recurso es obligatorio.",
                    "null": "El enlace del recurso es obligatorio.",
                    "blank": "El enlace del recurso no puede estar vacío.",
                    "invalid": "El enlace no es válido. Debe empezar por http:// o https://.",
                    "max_length": "El enlace no puede superar {max_length} caracteres.",
                }
            },
            "order": {"error_messages": ORDER_ERRORS},
        }

    def validate_url(self, url):
        if urlsplit(url).scheme.lower() not in ("http", "https"):
            raise serializers.ValidationError(
                "El enlace no es válido. Debe empezar por http:// o https://."
            )
        return url

    def validate(self, attrs):
        category = attrs.get("category", getattr(self.instance, "category", None))
        name = attrs.get("name", getattr(self.instance, "name", None))
        duplicated = AcademicResource.objects.filter(category=category, name__iexact=name)
        if self.instance is not None:
            duplicated = duplicated.exclude(pk=self.instance.pk)
        if duplicated.exists():
            raise serializers.ValidationError(
                {"name": ["Ya existe un recurso con este nombre en la categoría."]}
            )
        return attrs


# --- Library guides (HU-29) --------------------------------------------------------------

MAX_GUIDE_PDF_BYTES = 10 * 1024 * 1024
GUIDE_EMPTY_MESSAGE = "La guía necesita el texto, un enlace o un PDF."


class GuideFileSerializer(serializers.Serializer):
    url = serializers.CharField()
    name = serializers.CharField()
    size = serializers.IntegerField(help_text="Bytes.")


class GuideSerializer(serializers.ModelSerializer):
    """A guide as the community and the staff see it. `file` is null without a PDF."""

    file = serializers.SerializerMethodField()

    class Meta:
        model = Guide
        fields = [
            "id",
            "title",
            "description",
            "body",
            "link",
            "file",
            "campus",
            "is_published",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(GuideFileSerializer(allow_null=True))
    def get_file(self, guide) -> dict | None:
        if not guide.file:
            return None
        request = self.context.get("request")
        url = guide.file.url
        return {
            "url": request.build_absolute_uri(url) if request else url,
            "name": guide.file_name or guide.file.name.rsplit("/", 1)[-1],
            # Stored on upload: asking the bucket would be one request per guide.
            "size": guide.file_size,
        }


class GuideWriteSerializer(serializers.ModelSerializer):
    """Create or edit a guide. The PDF goes as multipart/form-data in `file` (only PDF, up to
    10 MB); without a new PDF the body can be JSON, and `file: null` removes it. `link: null`
    removes the link (a link guide turned into a written one)."""

    link = serializers.URLField(required=False, allow_blank=True, allow_null=True, max_length=500)
    file = serializers.FileField(required=False, allow_null=True, allow_empty_file=False)

    class Meta:
        model = Guide
        fields = ["title", "description", "body", "link", "file", "campus", "is_published"]

    def validate_link(self, value):
        return value or ""

    def validate_file(self, upload):
        if not upload:
            return ""
        if upload.size > MAX_GUIDE_PDF_BYTES:
            raise serializers.ValidationError("El PDF no puede pesar más de 10 MB.")
        head = upload.read(5)
        upload.seek(0)
        if head != b"%PDF-":
            raise serializers.ValidationError("El archivo debe ser un PDF.")
        return upload

    def validate(self, attrs):
        current = self.instance
        body = attrs.get("body", current.body if current else "")
        link = attrs.get("link", current.link if current else "")
        file = attrs.get("file", current.file if current else "")
        if not (body.strip() or link or file):
            raise serializers.ValidationError({"detail": [GUIDE_EMPTY_MESSAGE]})
        if attrs.get("file"):
            attrs["file_name"] = attrs["file"].name
            attrs["file_size"] = attrs["file"].size
        elif "file" in attrs:
            attrs["file_name"] = ""
            attrs["file_size"] = 0
        return attrs

    def to_representation(self, instance):
        return GuideSerializer(instance, context=self.context).data


# --- Photos of the home screen (#290) ----------------------------------------------------

TOO_MANY_PHOTOS_MESSAGE = (
    f"Ya hay {MAX_PUBLISHED_HOME_PHOTOS} fotos publicadas; oculta una antes de publicar otra."
)


class HomePhotoSerializer(serializers.ModelSerializer):
    image = serializers.ImageField(
        error_messages=image_error_messages("La imagen"),
        help_text="JPG, PNG o WEBP de hasta 5 MB, por multipart/form-data.",
    )

    class Meta:
        model = HomePhoto
        fields = ["id", "image", "description", "order", "is_published", "updated_at"]
        read_only_fields = ["id", "updated_at"]
        extra_kwargs = {
            "description": {
                "error_messages": {
                    "required": "La descripción es obligatoria (la lee el lector de pantalla).",
                    "blank": "La descripción es obligatoria (la lee el lector de pantalla).",
                }
            }
        }

    def validate_image(self, image):
        if not image:
            raise serializers.ValidationError("La imagen es obligatoria.")
        return validate_image(image, "La imagen")

    def validate(self, attrs):
        publishing = attrs.get(
            "is_published", self.instance.is_published if self.instance else False
        )
        if publishing:
            others = HomePhoto.objects.filter(is_published=True)
            if self.instance:
                others = others.exclude(pk=self.instance.pk)
            if others.count() >= MAX_PUBLISHED_HOME_PHOTOS:
                raise serializers.ValidationError({"is_published": [TOO_MANY_PHOTOS_MESSAGE]})
        return attrs


class HomePhotoReorderSerializer(serializers.Serializer):
    """Body of POST /api/v1/portal/manage/home-photos/reorder/."""

    items = ContentReorderItemSerializer(many=True, allow_empty=False)

    def validate_items(self, items):
        ids = [item["id"] for item in items]
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("Hay fotos repetidas en la lista.")
        existing = set(HomePhoto.objects.filter(pk__in=ids).values_list("pk", flat=True))
        if missing := [pk for pk in ids if pk not in existing]:
            raise serializers.ValidationError(
                f"No existen fotos con id: {', '.join(map(str, missing))}."
            )
        return items


# --- Services of the portal: administration (HU-01) ---------------------------------------


class ServiceCategoryManageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceCategory
        fields = ["id", "name", "slug", "description", "order"]


class ServiceWriteSerializer(serializers.ModelSerializer):
    """A service as the administration edits it. `is_published` shows it in the portal;
    `is_active` false keeps it listed but marked as unavailable."""

    category = serializers.PrimaryKeyRelatedField(
        queryset=ServiceCategory.objects.all(),
        error_messages={"does_not_exist": "La categoría no existe."},
    )
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Service
        fields = [
            "id",
            "category",
            "category_name",
            "name",
            "slug",
            "summary",
            "description",
            "target_audience",
            "request_method",
            "schedule",
            "access_url",
            "requires_authentication",
            "is_published",
            "is_active",
            "order",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "slug": {
                "validators": [
                    UniqueValidator(
                        queryset=Service.objects.all(),
                        message="Ya existe un servicio con ese slug.",
                    )
                ]
            }
        }
