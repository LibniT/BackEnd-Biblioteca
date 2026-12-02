from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode

from . import selectors, services
from .models import TrainingLine, TrainingRequest
from .serializers import (
    AssignSerializer,
    CloseSerializer,
    ManageTrainingRequestDetailSerializer,
    ManageTrainingRequestSerializer,
    PersonBriefSerializer,
    ProposeDateSerializer,
    PublicTrainingLineSerializer,
    RateTrainingSerializer,
    ReasonSerializer,
    RejectTrainingSerializer,
    RequiredReasonSerializer,
    StaffCancelTrainingSerializer,
    TrainingInboxQuerySerializer,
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
            "usuario (HU-10, CA1). Los datos de la capacitación y `accept_terms: true` son "
            "obligatorios (CA2); `estimated_participants` va de 1 a `training-max-participants` "
            "(25). `notes` (novedades) es opcional. Los datos del solicitante (`contact_phone`, "
            "`campus`, `education_level`, `faculty`, `program`, `semester`) que no se envíen se "
            "toman del perfil. Si la fecha no es hábil o no cumple la anticipación mínima, "
            "responde 400 con una fecha sugerida en el mensaje de `desired_date` (CA3)."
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
            .order_by("-service_request__created_at", "-pk")
        )

    def get_serializer_class(self):
        if self.request.method == "POST":
            return TrainingRequestCreateSerializer
        return TrainingRequestSerializer

    def create(self, request, *args, **kwargs):
        serializer = TrainingRequestCreateSerializer(
            data=request.data, context={"request": request}
        )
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


# --- Management of training requests (HU-12) ---------------------------------------------


class ManageRequestsMixin:
    permission_classes = [HasPermissionCode]
    required_permission = services.MANAGE_REQUESTS


@extend_schema(
    summary="Bandeja de solicitudes de capacitación",
    description=(
        "Solicitudes de todos los usuarios, la más reciente primero. Filtros: `status`, "
        "`line`, `responsible` y la fecha deseada entre `from` y `to` (ambos incluidos)."
    ),
    parameters=[TrainingInboxQuerySerializer],
    tags=TAGS,
)
class TrainingInboxView(ManageRequestsMixin, ListAPIView):
    serializer_class = ManageTrainingRequestSerializer

    def get_queryset(self):
        query = TrainingInboxQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return selectors.training_inbox(query.validated_data)


@extend_schema(
    summary="Responsables elegibles para una capacitación",
    description=(
        "Personas que pueden ser responsables de una solicitud: usuarios activos con el "
        "permiso de gestionar solicitudes de capacitación (CA3). Para llenar el selector "
        "de «Asignar responsable» y «Cerrar». Solo `id` y `name`; sin paginar."
    ),
    tags=TAGS,
)
class TrainingResponsibleListView(ManageRequestsMixin, ListAPIView):
    serializer_class = PersonBriefSerializer
    pagination_class = None  # the staff of one area: a short list

    def get_queryset(self):
        return selectors.eligible_responsibles(services.MANAGE_REQUESTS)


@extend_schema(
    summary="Detalle de una solicitud de capacitación (personal)",
    description="Datos de la solicitud y su historial de cambios de estado.",
    responses={200: ManageTrainingRequestDetailSerializer},
    tags=TAGS,
)
class TrainingManageDetailView(ManageRequestsMixin, APIView):
    def get(self, request, pk):
        training = selectors.training_with_history(TrainingRequest.objects.all(), pk)
        if training is None:
            raise NotFound()
        return Response(ManageTrainingRequestDetailSerializer(training).data)


INVALID_TRANSITION_RESPONSE = OpenApiResponse(
    description="La acción no es válida en el estado actual de la solicitud.",
    examples=[
        OpenApiExample(
            "Ya aprobada",
            value={"detail": "No se puede aprobar una solicitud en estado aprobada."},
        )
    ],
)


class TrainingActionView(APIView):
    """Applies one action of services.transition() to a training request."""

    action = ""
    input_serializer = ReasonSerializer
    output_serializer = ManageTrainingRequestDetailSerializer

    def trainings(self):
        return TrainingRequest.objects.all()

    def post(self, request, pk):
        training = get_object_or_404(self.trainings(), service_request_id=pk)
        data = self.input_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.transition(training, self.action, request.user, **data.validated_data)
        return Response(
            self.output_serializer(selectors.training_with_history(self.trainings(), pk)).data
        )


class ManageTrainingActionView(ManageRequestsMixin, TrainingActionView):
    pass


class OwnTrainingActionView(TrainingActionView):
    """Actions of the requester: someone else's request answers 404."""

    permission_classes = [IsAuthenticated]
    output_serializer = TrainingRequestSerializer

    def trainings(self):
        return TrainingRequest.objects.filter(service_request__requester=self.request.user)


def _action_view(name, base, action, input_serializer, summary, description):
    view = type(name, (base,), {"action": action, "input_serializer": input_serializer})
    return extend_schema_view(
        post=extend_schema(
            summary=summary,
            description=description,
            request=input_serializer,
            responses={200: base.output_serializer, 409: INVALID_TRANSITION_RESPONSE},
            tags=TAGS,
        )
    )(view)


TrainingApproveView = _action_view(
    "TrainingApproveView",
    ManageTrainingActionView,
    services.APPROVE,
    ReasonSerializer,
    "Aprobar solicitud de capacitación",
    "Solo una solicitud pendiente (CA1). Notifica al usuario.",
)
TrainingRejectView = _action_view(
    "TrainingRejectView",
    ManageTrainingActionView,
    services.REJECT,
    RejectTrainingSerializer,
    "Rechazar solicitud de capacitación",
    "Pendiente o con fecha propuesta. El motivo es obligatorio (CA2). Notifica al usuario. "
    "`reason_category` (opcional por ahora) es la categoría para las estadísticas.",
)
TrainingProposeDateView = _action_view(
    "TrainingProposeDateView",
    ManageTrainingActionView,
    services.PROPOSE_DATE,
    ProposeDateSerializer,
    "Proponer otra fecha",
    "Solo una solicitud pendiente, en día y hora hábiles (CA1). La fecha cambia cuando el "
    "usuario la acepta (CA4). Notifica al usuario.",
)
TrainingAssignView = _action_view(
    "TrainingAssignView",
    ManageTrainingActionView,
    services.ASSIGN,
    AssignSerializer,
    "Asignar responsable",
    "Pendiente o aprobada. El responsable debe ser personal de capacitaciones (CA3).",
)
TrainingCloseView = _action_view(
    "TrainingCloseView",
    ManageTrainingActionView,
    services.CLOSE,
    CloseSerializer,
    "Registrar resultado y cerrar",
    "Solo una solicitud aprobada con responsable. Queda Finalizada y se notifica (CA3).",
)
TrainingManageCancelView = _action_view(
    "TrainingManageCancelView",
    ManageTrainingActionView,
    services.CANCEL,
    StaffCancelTrainingSerializer,
    "Cancelar solicitud (personal)",
    "Pendiente, con fecha propuesta o aprobada. El motivo es obligatorio. "
    "`reason_category` (opcional por ahora) es la categoría para las estadísticas.",
)
TrainingAcceptDateView = _action_view(
    "TrainingAcceptDateView",
    OwnTrainingActionView,
    services.ACCEPT_DATE,
    ReasonSerializer,
    "Aceptar la fecha propuesta",
    "Solo el solicitante. La solicitud queda aprobada con la nueva fecha (CA4).",
)
TrainingDeclineDateView = _action_view(
    "TrainingDeclineDateView",
    OwnTrainingActionView,
    services.DECLINE_DATE,
    ReasonSerializer,
    "Rechazar la fecha propuesta",
    "Solo el solicitante. La solicitud vuelve a pendiente con su fecha original (CA4).",
)
TrainingCancelView = _action_view(
    "TrainingCancelView",
    OwnTrainingActionView,
    services.CANCEL_OWN,
    RequiredReasonSerializer,
    "Cancelar mi solicitud",
    "Pendiente o con fecha propuesta, en cualquier momento; aprobada, hasta las horas antes "
    "de la fecha que fija el parámetro general `cancel-min-hours` (por defecto 24); después "
    "responde 400. El motivo es obligatorio.",
)


class TrainingRateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Calificar mi capacitación",
        description=(
            "El solicitante la califica de 1 a 5, con un comentario opcional, una sola vez y "
            "cuando ya terminó (Finalizada). Otro estado responde 409; calificarla de nuevo, "
            "400. Una capacitación de otra persona responde 404."
        ),
        request=RateTrainingSerializer,
        responses={200: TrainingRequestSerializer},
        tags=["trainings"],
    )
    def post(self, request, pk):
        training = get_object_or_404(
            TrainingRequest, service_request_id=pk, service_request__requester=request.user
        )
        data = RateTrainingSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        training = services.rate_training(
            training,
            quality_rating=data.validated_data["quality_rating"],
            comment=data.validated_data.get("comment", ""),
        )
        return Response(TrainingRequestSerializer(training).data)
