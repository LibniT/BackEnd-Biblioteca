from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import status
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.core.permissions import HasPermissionCode

from .models import TrainingLine, TrainingRequest
from .serializers import (
    PublicTrainingLineSerializer,
    TrainingLineSerializer,
    TrainingRequestCreateSerializer,
    TrainingRequestSerializer,
)
from .services import create_training_request

TAGS = ["trainings"]
# Administration of training lines (HU-09). Seeded by trainings.0004.
MANAGE_LINES = "trainings.manage_lines"


@extend_schema_view(
    get=extend_schema(
        summary="Mis solicitudes de capacitación",
        description=(
            "Solicitudes de capacitación del usuario autenticado, la más reciente primero."
        ),
        tags=["trainings"],
    ),
    post=extend_schema(
        summary="Solicitar una capacitación",
        description=(
            "Registra la solicitud en estado Pendiente y deja en cola la notificación al "
            "usuario (HU-10, CA1). Todos los campos son obligatorios (CA2). Si la fecha no "
            "es hábil o no cumple la anticipación mínima, responde 400 con una fecha "
            "sugerida en el mensaje de `desired_date` (CA3)."
        ),
        request=TrainingRequestCreateSerializer,
        responses={201: TrainingRequestSerializer},
        tags=["trainings"],
    ),
)
class TrainingRequestListCreateView(ListCreateAPIView):
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return (
            TrainingRequest.objects.filter(service_request__requester=self.request.user)
            .select_related("service_request", "training_line")
            .order_by("-service_request__created_at")
        )

    def get_serializer_class(self):
        if self.request.method == "POST":
            return TrainingRequestCreateSerializer
        return TrainingRequestSerializer

    def create(self, request, *args, **kwargs):
        serializer = TrainingRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        training = create_training_request(requester=request.user, data=serializer.validated_data)
        return Response(TrainingRequestSerializer(training).data, status=status.HTTP_201_CREATED)


# --- Training lines (HU-09) --------------------------------------------------------------


@extend_schema(
    summary="Líneas de formación disponibles",
    description="Líneas activas para elegir al solicitar una capacitación (HU-09, CA1). Pública.",
    tags=TAGS,
)
class TrainingLineListView(ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = PublicTrainingLineSerializer
    pagination_class = None  # a short catalog
    queryset = TrainingLine.objects.filter(is_active=True).order_by("name")


class ManageLinesMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_LINES
    serializer_class = TrainingLineSerializer
    queryset = TrainingLine.objects.order_by("name")


DUPLICATE_NAME_RESPONSE = OpenApiResponse(
    description="Datos inválidos, por ejemplo un nombre repetido (CA2).",
    examples=[
        OpenApiExample("Nombre repetido", value={"name": ["Ya existe una línea con ese nombre."]})
    ],
)


@extend_schema_view(
    get=extend_schema(summary="Líneas de formación (administración)", tags=TAGS),
    post=extend_schema(
        summary="Crear línea de formación",
        description=(
            "La línea creada activa queda disponible para solicitudes (CA1). El nombre no "
            "puede repetirse, sin importar mayúsculas (CA2)."
        ),
        responses={201: TrainingLineSerializer, 400: DUPLICATE_NAME_RESPONSE},
        tags=TAGS,
    ),
)
class TrainingLineManageListView(ManageLinesMixin, ListCreateAPIView):
    pass


DEACTIVATE_DESCRIPTION = (
    "Para desactivar envía `is_active: false`. Si la línea tiene solicitudes activas "
    "(pendientes, con fecha propuesta o aprobadas), responde 409 con su número; repite la "
    "petición con `?confirm=true` para desactivarla igual (CA3). Las líneas no se eliminan."
)
CONFIRM_PARAMETER = OpenApiParameter(
    "confirm", OpenApiTypes.BOOL, description="true para desactivar aunque tenga solicitudes."
)
LINE_IN_USE_RESPONSE = OpenApiResponse(
    description="La línea tiene solicitudes activas y falta confirmar (CA3).",
    examples=[
        OpenApiExample(
            "Solicitudes activas",
            value={
                "detail": "La línea tiene 2 solicitud(es) activa(s). Para desactivarla de "
                "todas formas, repite la petición con ?confirm=true.",
                "active_requests": 2,
            },
        )
    ],
)


@extend_schema_view(
    get=extend_schema(summary="Detalle de línea de formación (administración)", tags=TAGS),
    put=extend_schema(
        summary="Editar línea de formación",
        description=DEACTIVATE_DESCRIPTION,
        parameters=[CONFIRM_PARAMETER],
        responses={
            200: TrainingLineSerializer,
            400: DUPLICATE_NAME_RESPONSE,
            409: LINE_IN_USE_RESPONSE,
        },
        tags=TAGS,
    ),
    patch=extend_schema(
        summary="Activar, desactivar o editar parcialmente una línea",
        description=DEACTIVATE_DESCRIPTION,
        parameters=[CONFIRM_PARAMETER],
        responses={
            200: TrainingLineSerializer,
            400: DUPLICATE_NAME_RESPONSE,
            409: LINE_IN_USE_RESPONSE,
        },
        tags=TAGS,
    ),
)
class TrainingLineManageDetailView(ManageLinesMixin, RetrieveUpdateAPIView):
    def get_serializer_context(self):
        confirm = self.request.query_params.get("confirm", "").lower() == "true"
        return {**super().get_serializer_context(), "confirm": confirm}
