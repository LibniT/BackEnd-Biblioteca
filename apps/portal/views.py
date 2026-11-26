from django.conf import settings
from django.db import transaction
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework.exceptions import ValidationError
from rest_framework.generics import (
    ListAPIView,
    ListCreateAPIView,
    RetrieveAPIView,
    RetrieveUpdateAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode
from apps.core.uploads import delete_replaced

from . import selectors, services
from .models import (
    MAX_PUBLISHED_HOME_PHOTOS,
    Content,
    ContentKind,
    ContentStatus,
    Guide,
    HomePhoto,
    ResourceCategory,
    Service,
    ServiceCategory,
)
from .serializers import (
    TOO_MANY_PHOTOS_MESSAGE,
    AcademicResourceWriteSerializer,
    ContentReorderSerializer,
    ContentSerializer,
    ContentWriteSerializer,
    GuideSerializer,
    GuideWriteSerializer,
    HomePhotoReorderSerializer,
    HomePhotoSerializer,
    KohaOpacStatusSerializer,
    RepositoryStatusSerializer,
    ResourceCategoryWithResourcesSerializer,
    ResourceCategoryWriteSerializer,
    ResourceListResponseSerializer,
    SelfArchiveSerializer,
    ServiceCategoryManageSerializer,
    ServiceCategoryWithServicesSerializer,
    ServiceDetailSerializer,
    ServiceListResponseSerializer,
    ServiceWriteSerializer,
)

NO_SERVICES_MESSAGE = "En este momento no hay servicios publicados. Vuelve a consultar más tarde."
KOHA_OPAC_UNAVAILABLE_MESSAGE = (
    "El catálogo en línea (OPAC) no está disponible temporalmente. Intenta de nuevo más tarde."
)
SELF_ARCHIVE_NOT_PUBLISHED_MESSAGE = (
    "La guía de autoarchivo aún no está publicada. Consulta más tarde o comunícate con la "
    "Biblioteca."
)
REPOSITORY_UNAVAILABLE_MESSAGE = (
    "El Repositorio Institucional no está disponible en este momento. Intenta de nuevo más tarde."
)
INVALID_CONTENT_TYPE_MESSAGE = (
    "Tipo de contenido no válido. Usa: " + ", ".join(ContentKind.values) + "."
)

NO_RESOURCES_MESSAGE = (
    "En este momento no hay recursos académicos disponibles. Vuelve a consultar más tarde."
)
CATEGORY_IN_USE_MESSAGE = (
    "No se puede eliminar la categoría porque tiene recursos. Muévelos o elimínalos primero."
)

# Permission codes (live in core_permission, seeded by migrations portal.0003 and 0004).
MANAGE_CONTENT = "portal.manage_content"
MANAGE_RESOURCES = "portal.manage_resources"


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
            "si responde (con `KOHA_OPAC_CHECK=false` no se verifica y basta la URL). Si "
            "`available` es true, el frontend redirige a `url` (se recomienda abrirla en una "
            "pestaña nueva para no perder la navegación del portal). Si es false, "
            "`message` trae el aviso de indisponibilidad temporal. Siempre responde 200."
        ),
        tags=["portal"],
        responses=KohaOpacStatusSerializer,
    )
    def get(self, request):
        url = settings.KOHA_OPAC_URL or None
        if settings.KOHA_OPAC_CHECK:
            available = services.is_url_available(url)
        else:
            available = services.is_web_url(url)
        return Response(
            {
                "url": url,
                "available": available,
                "staff_url": settings.KOHA_STAFF_URL or None,
                "message": None if available else KOHA_OPAC_UNAVAILABLE_MESSAGE,
            }
        )


# --- Self-archiving (HU-11) ------------------------------------------------------------


class SelfArchiveView(APIView):
    """Self-archiving guide and the deposit link of the Institutional Repository (HU-11)."""

    permission_classes = [AllowAny]

    @extend_schema(
        summary="Guía de autoarchivo",
        description=(
            "Procedimiento, requisitos, formatos y metadatos del autoarchivo (CA1) y la URL "
            "del depósito del Repositorio Institucional (CA2). Si la guía no está publicada, "
            "`guide` es null y `message` lo informa. Siempre responde 200."
        ),
        tags=["portal"],
        responses=SelfArchiveSerializer,
    )
    def get(self, request):
        guide = selectors.self_archive_guide()
        return Response(
            {
                "guide": (
                    {
                        "title": guide.title,
                        "body": guide.body,
                        "published_at": guide.published_at,
                        "updated_at": guide.updated_at,
                    }
                    if guide
                    else None
                ),
                "repository_url": selectors.repository_url(),
                "message": None if guide else SELF_ARCHIVE_NOT_PUBLISHED_MESSAGE,
            }
        )


class RepositoryStatusView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        summary="Disponibilidad del Repositorio Institucional",
        description=(
            "Verifica si el depósito responde (resultado guardado 5 minutos). Si `available` "
            "es true, el frontend redirige a `url` (CA2); si es false, muestra `message` (CA3). "
            "Siempre responde 200."
        ),
        tags=["portal"],
        responses=RepositoryStatusSerializer,
    )
    def get(self, request):
        url = selectors.repository_url()
        available = services.is_repository_available(url)
        return Response(
            {
                "url": url,
                "available": available,
                "message": None if available else REPOSITORY_UNAVAILABLE_MESSAGE,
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
    description=(
        "Responde 404 si el contenido no existe, no está publicado o su fecha de "
        "publicación aún no llega."
    ),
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
            "se envía `published_at`, se publica con la fecha actual; con una fecha futura, "
            "el portal lo muestra desde ese momento. Los datos incompletos o "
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


# --- Academic resources (HU-03) --------------------------------------------------------


class ResourceListView(APIView):
    """Public list of subscribed databases and institutional resources (HU-03)."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="portal_resources_list",
        summary="Recursos académicos externos agrupados por categoría",
        description=(
            "Lista los recursos activos (bases de datos suscritas y recursos institucionales), "
            "agrupados por categoría y ordenados. El frontend redirige a `url` (se recomienda "
            "abrirla en una pestaña nueva). Si `requires_authentication` es true y no hay "
            "sesión iniciada, `url` viene null: el frontend debe pedir el inicio de sesión y "
            "volver a consultar. Si no hay recursos, `categories` viene vacío y `message` trae "
            "el texto informativo."
        ),
        tags=["portal"],
        responses=ResourceListResponseSerializer,
    )
    def get(self, request):
        categories = selectors.categories_with_active_resources()
        data = ResourceCategoryWithResourcesSerializer(
            categories, many=True, context={"request": request}
        ).data
        return Response({"message": None if data else NO_RESOURCES_MESSAGE, "categories": data})


class ResourceManageMixin:
    """Administration of academic resources: requires `portal.manage_resources`."""

    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_RESOURCES


@extend_schema_view(
    get=extend_schema(
        summary="Categorías de recursos académicos (administración)",
        tags=["portal"],
    ),
    post=extend_schema(
        summary="Crear categoría de recursos académicos (administración)",
        tags=["portal"],
    ),
)
class ResourceCategoryManageListView(ResourceManageMixin, ListCreateAPIView):
    serializer_class = ResourceCategoryWriteSerializer
    queryset = ResourceCategory.objects.order_by("order", "name")


@extend_schema_view(
    get=extend_schema(
        summary="Detalle de una categoría de recursos (administración)", tags=["portal"]
    ),
    put=extend_schema(summary="Editar categoría de recursos (administración)", tags=["portal"]),
    patch=extend_schema(
        summary="Editar parcialmente una categoría de recursos (administración)", tags=["portal"]
    ),
    delete=extend_schema(
        summary="Eliminar categoría de recursos (administración)",
        description="Responde 400 si la categoría todavía tiene recursos.",
        tags=["portal"],
    ),
)
class ResourceCategoryManageDetailView(ResourceManageMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = ResourceCategoryWriteSerializer
    queryset = ResourceCategory.objects.all()

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError({"detail": [CATEGORY_IN_USE_MESSAGE]}) from exc


@extend_schema_view(
    get=extend_schema(
        summary="Recursos académicos (administración)",
        description=(
            "Lista todos los recursos, activos e inactivos. Filtra con `?category=<id>` y "
            "`?is_active=true|false`."
        ),
        parameters=[
            OpenApiParameter("category", OpenApiTypes.INT, description="Id de la categoría."),
            OpenApiParameter("is_active", OpenApiTypes.BOOL, description="true o false."),
        ],
        tags=["portal"],
    ),
    post=extend_schema(
        summary="Crear recurso académico (administración)",
        description=(
            "El enlace debe empezar por http:// o https:// y el nombre no puede repetirse "
            "dentro de la misma categoría."
        ),
        tags=["portal"],
    ),
)
class ResourceManageListView(ResourceManageMixin, ListCreateAPIView):
    serializer_class = AcademicResourceWriteSerializer

    def get_queryset(self):
        resources = selectors.all_resources()
        params = self.request.query_params
        category = params.get("category")
        if category:
            if not category.isdigit():
                raise ValidationError({"category": ["`category` debe ser el id de la categoría."]})
            resources = resources.filter(category_id=int(category))
        is_active = params.get("is_active")
        if is_active:
            if is_active.lower() not in ("true", "false"):
                raise ValidationError({"is_active": ["`is_active` debe ser true o false."]})
            resources = resources.filter(is_active=is_active.lower() == "true")
        return resources


@extend_schema_view(
    get=extend_schema(summary="Detalle de un recurso académico (administración)", tags=["portal"]),
    put=extend_schema(summary="Editar recurso académico (administración)", tags=["portal"]),
    patch=extend_schema(
        summary="Editar parcialmente un recurso académico (administración)",
        description="Envía `is_active: false` para ocultarlo del portal sin eliminarlo.",
        tags=["portal"],
    ),
    delete=extend_schema(summary="Eliminar recurso académico (administración)", tags=["portal"]),
)
class ResourceManageDetailView(ResourceManageMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = AcademicResourceWriteSerializer

    def get_queryset(self):
        return selectors.all_resources()


# --- Library guides (HU-29) --------------------------------------------------------------

MANAGE_HOME_PHOTOS = "portal.manage_home_photos"


@extend_schema(
    summary="Guías publicadas",
    description="Las guías que publica la biblioteca, sin sesión. `updated_at` lleva fecha y "
    "hora: sirve para saber si la copia guardada en el celular está al día.",
    tags=["portal"],
)
class GuideListView(ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = GuideSerializer
    queryset = Guide.objects.filter(is_published=True)


@extend_schema(summary="Detalle de una guía publicada", tags=["portal"])
class GuideDetailView(RetrieveAPIView):
    permission_classes = [AllowAny]
    serializer_class = GuideSerializer
    queryset = Guide.objects.filter(is_published=True)


class GuideManageMixin:
    """Guides are portal contents: `portal.manage_content`."""

    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_CONTENT
    serializer_class = GuideWriteSerializer
    queryset = Guide.objects.all()


@extend_schema_view(
    get=extend_schema(
        summary="Guías (administración)",
        description="Todas, publicadas u ocultas.",
        responses=GuideSerializer(many=True),
        tags=["portal"],
    ),
    post=extend_schema(
        summary="Crear guía (administración)",
        description=(
            "Escrita (`body`), con enlace (`link`) o con PDF (`file`, solo PDF de hasta 10 MB, "
            "por multipart/form-data); necesita al menos una de las tres. `is_published` la "
            "muestra a la comunidad."
        ),
        responses={201: GuideSerializer},
        tags=["portal"],
    ),
)
class GuideManageListView(GuideManageMixin, ListCreateAPIView):
    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user, updated_by=self.request.user)


@extend_schema_view(
    get=extend_schema(
        summary="Detalle de una guía (administración)", responses=GuideSerializer, tags=["portal"]
    ),
    put=extend_schema(
        summary="Editar guía (administración)", responses=GuideSerializer, tags=["portal"]
    ),
    patch=extend_schema(
        summary="Editar parcialmente una guía (administración)",
        description="`is_published` la publica u oculta; `link: null` quita el enlace; con un "
        "PDF nuevo va por multipart/form-data y `file: null` lo quita.",
        responses=GuideSerializer,
        tags=["portal"],
    ),
    delete=extend_schema(summary="Eliminar guía (administración)", tags=["portal"]),
)
class GuideManageDetailView(GuideManageMixin, RetrieveUpdateDestroyAPIView):
    def perform_update(self, serializer):
        old = serializer.instance.file.name
        guide = serializer.save(updated_by=self.request.user)
        if old != guide.file.name:
            delete_replaced(guide.file.storage, old)

    def perform_destroy(self, instance):
        name, storage = instance.file.name, instance.file.storage
        instance.delete()
        delete_replaced(storage, name)


# --- Photos of the home screen (#290) ----------------------------------------------------


@extend_schema(
    summary="Fotos de Inicio publicadas",
    description="Las fotos del carrusel de Inicio, en su orden (máximo 5), sin sesión.",
    tags=["portal"],
)
class HomePhotoListView(ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = HomePhotoSerializer
    pagination_class = None
    queryset = HomePhoto.objects.filter(is_published=True)


def check_published_limit(serializer) -> None:
    """At most 5 published photos, also when two requests publish at the same moment.

    The serializer already checked it, but without a lock; here the published ones are
    locked, so a second request waits for the first and then counts again.
    """
    instance = serializer.instance
    publishing = serializer.validated_data.get(
        "is_published", instance.is_published if instance else False
    )
    if not publishing:
        return
    published = HomePhoto.objects.select_for_update().filter(is_published=True)
    if instance is not None:
        published = published.exclude(pk=instance.pk)
    if len(published) >= MAX_PUBLISHED_HOME_PHOTOS:
        raise ValidationError({"is_published": [TOO_MANY_PHOTOS_MESSAGE]})


class HomePhotoManageMixin:
    """Requires `portal.manage_home_photos` (a role or the person's extra permission)."""

    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_HOME_PHOTOS
    serializer_class = HomePhotoSerializer
    queryset = HomePhoto.objects.all()


@extend_schema_view(
    get=extend_schema(summary="Fotos de Inicio (administración)", tags=["portal"]),
    post=extend_schema(
        summary="Agregar foto de Inicio (administración)",
        description=(
            "Por multipart/form-data: `image` (JPG, PNG o WEBP de hasta 5 MB), `description` "
            "(obligatoria, para el lector de pantalla), `order` e `is_published`. Con 5 "
            "publicadas, publicar otra responde 400."
        ),
        tags=["portal"],
    ),
)
class HomePhotoManageListView(HomePhotoManageMixin, ListCreateAPIView):
    pagination_class = None

    @transaction.atomic
    def perform_create(self, serializer):
        check_published_limit(serializer)
        serializer.save(created_by=self.request.user, updated_by=self.request.user)


@extend_schema_view(
    get=extend_schema(summary="Detalle de una foto de Inicio (administración)", tags=["portal"]),
    put=extend_schema(summary="Editar foto de Inicio (administración)", tags=["portal"]),
    patch=extend_schema(
        summary="Editar parcialmente una foto de Inicio (administración)",
        description="`is_published` la publica u oculta (máximo 5 publicadas); una imagen "
        "nueva va por multipart/form-data.",
        tags=["portal"],
    ),
    delete=extend_schema(summary="Eliminar foto de Inicio (administración)", tags=["portal"]),
)
class HomePhotoManageDetailView(HomePhotoManageMixin, RetrieveUpdateDestroyAPIView):
    @transaction.atomic
    def perform_update(self, serializer):
        check_published_limit(serializer)
        old = serializer.instance.image.name
        photo = serializer.save(updated_by=self.request.user)
        if old != photo.image.name:
            delete_replaced(photo.image.storage, old)

    def perform_destroy(self, instance):
        name, storage = instance.image.name, instance.image.storage
        instance.delete()
        delete_replaced(storage, name)


class HomePhotoReorderView(HomePhotoManageMixin, APIView):
    @extend_schema(
        summary="Ordenar fotos de Inicio (administración)",
        description="Recibe `items: [{id, order}]` y cambia el orden de todas en una sola "
        "transacción; un id repetido o inexistente responde 400 sin cambiar nada.",
        request=HomePhotoReorderSerializer,
        responses=HomePhotoSerializer(many=True),
        tags=["portal"],
    )
    def post(self, request):
        serializer = HomePhotoReorderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_order = {item["id"]: item["order"] for item in serializer.validated_data["items"]}
        with transaction.atomic():
            photos = list(HomePhoto.objects.select_for_update().filter(pk__in=new_order))
            now = timezone.now()
            for photo in photos:
                photo.order = new_order[photo.pk]
                photo.updated_by = request.user
                photo.updated_at = now  # bulk_update skips auto_now
            HomePhoto.objects.bulk_update(photos, ["order", "updated_by", "updated_at"])
        return Response(HomePhotoSerializer(HomePhoto.objects.all(), many=True).data)


# --- Services of the portal: administration (HU-01) ---------------------------------------


class ServiceManageMixin:
    """The services are portal contents: `portal.manage_content`."""

    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_CONTENT


@extend_schema(summary="Categorías de servicios (administración)", tags=["portal"])
class ServiceCategoryManageListView(ServiceManageMixin, ListAPIView):
    serializer_class = ServiceCategoryManageSerializer
    pagination_class = None
    queryset = ServiceCategory.objects.order_by("order", "name")


@extend_schema_view(
    get=extend_schema(
        summary="Servicios del portal (administración)",
        description="Todos, publicados o no, activos o no.",
        tags=["portal"],
    ),
    post=extend_schema(summary="Crear servicio del portal (administración)", tags=["portal"]),
)
class ServiceManageListView(ServiceManageMixin, ListCreateAPIView):
    serializer_class = ServiceWriteSerializer
    queryset = Service.objects.select_related("category")


@extend_schema_view(
    get=extend_schema(summary="Detalle de un servicio (administración)", tags=["portal"]),
    put=extend_schema(summary="Editar servicio del portal (administración)", tags=["portal"]),
    patch=extend_schema(
        summary="Editar parcialmente un servicio (administración)",
        description="`is_active: false` lo deja fuera de servicio (el portal lo sigue "
        "mostrando, deshabilitado); `is_published: false` lo saca del portal. No se borran: "
        "las solicitudes guardan su servicio.",
        tags=["portal"],
    ),
)
class ServiceManageDetailView(ServiceManageMixin, RetrieveUpdateAPIView):
    serializer_class = ServiceWriteSerializer
    queryset = Service.objects.select_related("category")
    lookup_field = "slug"
