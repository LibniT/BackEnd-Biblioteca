from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework.exceptions import ValidationError
from rest_framework.generics import (
    ListAPIView,
    ListCreateAPIView,
    RetrieveAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode

from . import selectors, services
from .models import Content, ContentKind, ContentStatus
from .serializers import (
    ContentReorderSerializer,
    ContentSerializer,
    ContentWriteSerializer,
    KohaOpacStatusSerializer,
    ServiceCategoryWithServicesSerializer,
    ServiceDetailSerializer,
    ServiceListResponseSerializer,
)

NO_SERVICES_MESSAGE = "En este momento no hay servicios publicados. Vuelve a consultar más tarde."
KOHA_OPAC_UNAVAILABLE_MESSAGE = (
    "El catálogo en línea (OPAC) no está disponible temporalmente. Intenta de nuevo más tarde."
)
INVALID_CONTENT_TYPE_MESSAGE = (
    "Tipo de contenido no válido. Usa: " + ", ".join(ContentKind.values) + "."
)

# Permission code (lives in core_permission, seeded by migration portal.0003).
MANAGE_CONTENT = "portal.manage_content"


class ServiceListView(APIView):
    """Public list of the library services grouped by category (HU-01, CA1 and CA3)."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="portal_services_list",
        summary="Servicios del portal agrupados por categoría",
        description=(
            "Lista los servicios publicados, agrupados por categoría y ordenados. "
            "Un servicio temporalmente inactivo aparece con `is_available: false` para "
            "mostrarlo deshabilitado. Si no hay servicios publicados, `categories` viene "
            "vacío y `message` trae el texto informativo. Si `requires_authentication` es "
            "true, el frontend debe redirigir al inicio de sesión antes de abrir `access_url`."
        ),
        tags=["portal"],
        responses=ServiceListResponseSerializer,
    )
    def get(self, request):
        categories = selectors.categories_with_published_services()
        data = ServiceCategoryWithServicesSerializer(categories, many=True).data
        return Response({"message": None if data else NO_SERVICES_MESSAGE, "categories": data})


@extend_schema(
    summary="Detalle de un servicio del portal",
    description=(
        "Descripción, público objetivo, forma de solicitud y horarios (CA2). "
        "Responde 404 si el servicio no existe o no está publicado."
    ),
    tags=["portal"],
)
class ServiceDetailView(RetrieveAPIView):
    permission_classes = [AllowAny]
    serializer_class = ServiceDetailSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return selectors.published_services()


class KohaOpacView(APIView):
    """Public access point to the Koha OPAC catalog (HU-02, CA1, CA2 and CA3)."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="portal_koha_opac_status",
        summary="Acceso al catálogo OPAC de Koha",
        description=(
            "Devuelve la URL del catálogo público (OPAC) de Koha y verifica en ese momento "
            "si responde. Si `available` es true, el frontend redirige a `url` (se recomienda "
            "abrirla en una pestaña nueva para no perder la navegación del portal). Si es false, "
            "`message` trae el aviso de indisponibilidad temporal. Siempre responde 200."
        ),
        tags=["portal"],
        responses=KohaOpacStatusSerializer,
    )
    def get(self, request):
        url = settings.KOHA_OPAC_URL or None
        available = services.is_url_available(url)
        return Response(
            {
                "url": url,
                "available": available,
                "message": None if available else KOHA_OPAC_UNAVAILABLE_MESSAGE,
            }
        )


# --- Portal contents (HU-04) -----------------------------------------------------------


@extend_schema(
    summary="Contenidos publicados del portal",
    description=(
        "Lista los avisos, noticias y páginas informativas publicados, en el orden definido "
        "por el administrador (`order`, luego los más recientes). Filtra por tipo con "
        "`?content_type=`; responde 400 si el tipo no es válido."
    ),
    tags=["portal"],
    parameters=[
        OpenApiParameter(
            "content_type",
            OpenApiTypes.STR,
            enum=ContentKind.values,
            description="Tipo de contenido: NOTICE (aviso), NEWS (noticia), PAGE (página).",
        )
    ],
)
class ContentListView(ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = ContentSerializer

    def get_queryset(self):
        content_type = self.request.query_params.get("content_type") or None
        if content_type is not None and content_type not in ContentKind.values:
            raise ValidationError({"content_type": [INVALID_CONTENT_TYPE_MESSAGE]})
        return selectors.published_contents(content_type)


@extend_schema(
    summary="Detalle de un contenido del portal",
    description="Responde 404 si el contenido no existe o no está publicado.",
    tags=["portal"],
)
class ContentDetailView(RetrieveAPIView):
    permission_classes = [AllowAny]
    serializer_class = ContentSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return selectors.published_contents()


class ContentManageMixin:
    """Administration of portal contents: requires `portal.manage_content`."""

    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_CONTENT


@extend_schema_view(
    get=extend_schema(
        summary="Contenidos del portal (administración)",
        description="Lista todos los contenidos en cualquier estado, en el orden del portal.",
        tags=["portal"],
    ),
    post=extend_schema(
        summary="Crear contenido del portal (administración)",
        description=(
            "Crea un aviso, noticia o página informativa (CA1). Si `status` es PUBLISHED y no "
            "se envía `published_at`, se publica con la fecha actual. Los datos incompletos o "
            "inválidos responden 400 con el mensaje de cada campo (CA3)."
        ),
        tags=["portal"],
    ),
)
class ContentManageListView(ContentManageMixin, ListCreateAPIView):
    serializer_class = ContentWriteSerializer

    def get_queryset(self):
        return selectors.all_contents()

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user, updated_by=self.request.user)


@extend_schema_view(
    get=extend_schema(summary="Detalle de un contenido (administración)", tags=["portal"]),
    put=extend_schema(summary="Editar contenido del portal (administración)", tags=["portal"]),
    patch=extend_schema(
        summary="Editar parcialmente un contenido del portal (administración)", tags=["portal"]
    ),
    delete=extend_schema(summary="Eliminar contenido del portal (administración)", tags=["portal"]),
)
class ContentManageDetailView(ContentManageMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = ContentWriteSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return selectors.all_contents()

    def perform_update(self, serializer):
        serializer.save(updated_by=self.request.user)


class ContentStatusView(ContentManageMixin, APIView):
    """Base of the publish / hide actions: moves the content to `target_status`."""

    target_status: str

    def post(self, request, slug):
        content = get_object_or_404(Content, slug=slug)
        content.status = self.target_status
        if self.target_status == ContentStatus.PUBLISHED and content.published_at is None:
            content.published_at = timezone.now()
        content.updated_by = request.user
        content.save(update_fields=["status", "published_at", "updated_by", "updated_at"])
        return Response(ContentWriteSerializer(content).data)


@extend_schema(
    summary="Publicar contenido (administración)",
    description=(
        "Pone el contenido en estado PUBLISHED para que se vea en el portal (CA1). Si aún no "
        "tiene fecha de publicación se asigna la actual; publicar de nuevo no la cambia."
    ),
    tags=["portal"],
    request=None,
    responses=ContentWriteSerializer,
)
class ContentPublishView(ContentStatusView):
    target_status = ContentStatus.PUBLISHED


@extend_schema(
    summary="Ocultar contenido (administración)",
    description="Pone el contenido en estado HIDDEN: deja de ser visible en el portal (CA2).",
    tags=["portal"],
    request=None,
    responses=ContentWriteSerializer,
)
class ContentHideView(ContentStatusView):
    target_status = ContentStatus.HIDDEN


class ContentReorderView(ContentManageMixin, APIView):
    """Change the order of several contents at once (HU-04, CA4)."""

    @extend_schema(
        summary="Reordenar contenidos del portal (administración)",
        description=(
            "Recibe `items: [{id, order}]` y actualiza el orden de todos en una sola "
            "transacción: si un id está repetido o no existe, no cambia nada y responde 400. "
            "Devuelve todos los contenidos en el nuevo orden."
        ),
        tags=["portal"],
        request=ContentReorderSerializer,
        responses=ContentWriteSerializer(many=True),
    )
    def post(self, request):
        serializer = ContentReorderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_order = {item["id"]: item["order"] for item in serializer.validated_data["items"]}

        now = timezone.now()
        with transaction.atomic():
            contents = list(Content.objects.select_for_update().filter(pk__in=new_order))
            for content in contents:
                content.order = new_order[content.pk]
                content.updated_by = request.user
                content.updated_at = now  # bulk_update skips auto_now
            Content.objects.bulk_update(contents, ["order", "updated_by", "updated_at"])

        return Response(ContentWriteSerializer(selectors.all_contents(), many=True).data)
