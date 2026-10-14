from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.generics import ListCreateAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import TrainingRequest
from .serializers import TrainingRequestCreateSerializer, TrainingRequestSerializer
from .services import create_training_request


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
