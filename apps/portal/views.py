from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import selectors, services
from .serializers import (
    KohaOpacStatusSerializer,
    ServiceCategoryWithServicesSerializer,
    ServiceDetailSerializer,
    ServiceListResponseSerializer,
)

NO_SERVICES_MESSAGE = "En este momento no hay servicios publicados. Vuelve a consultar más tarde."
KOHA_OPAC_UNAVAILABLE_MESSAGE = (
    "El catálogo en línea (OPAC) no está disponible temporalmente. Intenta de nuevo más tarde."
)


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
