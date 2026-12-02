"""Advisories API (RF-13, RF-14, RF-15).

The user requests an advisory and it waits for the librarian, who approves it with a date
(answers 1.1). manage/ requires `advisories.manage_advisories` (the administrator role).
The agenda only shows the appointments the user attends as facilitator (HU-15).
"""

import datetime

from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode

from . import selectors, services
from .models import AdvisoryAppointment, AdvisoryTopic
from .serializers import (
    MANAGE_ADVISORIES,
    AdvisoryRejectSerializer,
    AdvisoryStaffCancelSerializer,
    AdvisoryTopicSerializer,
    AgendaAppointmentSerializer,
    AgendaQuerySerializer,
    AgendaResponseSerializer,
    AppointmentDetailSerializer,
    AppointmentRequestSerializer,
    AppointmentSerializer,
    ApproveSerializer,
    InboxQuerySerializer,
    ManageAppointmentDetailSerializer,
    ManageAppointmentSerializer,
    OptionalReasonSerializer,
    PublicTopicSerializer,
    RateAppointmentSerializer,
    RecordAppointmentSerializer,
    RescheduleSerializer,
)

TAGS = ["advisories"]
TOPIC_IN_USE_MESSAGE = "El tema tiene solicitudes: desactívalo en lugar de eliminarlo."
INVALID_TRANSITION = OpenApiResponse(description="La solicitud no permite esa acción (409).")


class ManageAdvisoriesMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_ADVISORIES


# --- Topics (HU-13) ------------------------------------------------------------------------


@extend_schema_view(
    get=extend_schema(summary="Temas de asesoría (administración)", tags=TAGS),
    post=extend_schema(summary="Crear tema de asesoría", tags=TAGS),
)
class TopicManageListView(ManageAdvisoriesMixin, ListCreateAPIView):
    serializer_class = AdvisoryTopicSerializer

    def get_queryset(self):
        topics = AdvisoryTopic.objects.order_by("name")
        term = self.request.query_params.get("search", "").strip()
        return topics.filter(name__icontains=term) if term else topics


@extend_schema_view(
    get=extend_schema(summary="Detalle de tema (administración)", tags=TAGS),
    put=extend_schema(summary="Editar tema", tags=TAGS),
    patch=extend_schema(summary="Editar parcialmente un tema", tags=TAGS),
    delete=extend_schema(
        summary="Eliminar tema",
        description="Responde 400 si el tema tiene solicitudes: desactívalo.",
        tags=TAGS,
    ),
)
class TopicManageDetailView(ManageAdvisoriesMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = AdvisoryTopicSerializer
    queryset = AdvisoryTopic.objects.all()

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError({"detail": [TOPIC_IN_USE_MESSAGE]}) from exc


@extend_schema(summary="Temas de asesoría disponibles", tags=TAGS)
class TopicListView(ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = PublicTopicSerializer
    pagination_class = None
    queryset = AdvisoryTopic.objects.filter(is_active=True).order_by("name")


# --- Requester (HU-14) ---------------------------------------------------------------------


def _mine(user):
    return selectors.appointments().filter(service_request__requester=user)


@extend_schema_view(
    get=extend_schema(summary="Mis solicitudes de asesoría", tags=TAGS),
    post=extend_schema(
        summary="Solicitar una asesoría",
        description=(
            "Tema, modalidad (presencial o virtual), necesidad, fecha y hora deseadas y los "
            "datos del formulario (respuesta 1.1). Programa y semestre se toman del perfil si "
            "no se envían (obligatorios para estudiantes). `members` lleva los nombres de los "
            "demás integrantes (group_size - 1; máximo `advisory-max-group` personas). Exige "
            "`accept_terms: true`, la anticipación de `min-notice-days` (por defecto 3 días), "
            "un día hábil, el horario de atención y, si hay periodos académicos activos, que "
            "la fecha esté en uno. Queda Pendiente hasta que la Biblioteca la apruebe."
        ),
        request=AppointmentRequestSerializer,
        responses={201: AppointmentSerializer},
        tags=TAGS,
    ),
)
class AppointmentListView(ListAPIView):
    serializer_class = AppointmentSerializer

    def get_queryset(self):
        return _mine(self.request.user).order_by("-service_request__created_at", "-pk")

    def post(self, request):
        data = AppointmentRequestSerializer(data=request.data, context={"request": request})
        data.is_valid(raise_exception=True)
        appointment = services.request_appointment(request.user, data.validated_data)
        return Response(AppointmentSerializer(appointment).data, status=status.HTTP_201_CREATED)


class AppointmentCancelView(APIView):
    @extend_schema(
        summary="Cancelar mi asesoría",
        description=(
            "Pendiente: en cualquier momento. Aprobada: hasta las horas antes de la fecha "
            "que fija `cancel-min-hours` (por defecto 24); después responde 400. El motivo "
            "es opcional. Se avisa por correo."
        ),
        request=OptionalReasonSerializer,
        responses={200: AppointmentSerializer, 409: INVALID_TRANSITION},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(_mine(request.user), pk=pk)
        data = OptionalReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.cancel_appointment(
            appointment, request.user, reason=data.validated_data.get("reason"), by_requester=True
        )
        return Response(AppointmentSerializer(_mine(request.user).get(pk=pk)).data)


class AppointmentRescheduleView(APIView):
    @extend_schema(
        summary="Reprogramar mi asesoría",
        description=(
            "Decisión 2: la solicitud actual se cancela de inmediato y se crea una nueva con "
            "la fecha y hora deseadas, marcada como reprogramación (`rescheduled_from`), que "
            "debe aprobarse de nuevo. Mismo plazo que la cancelación y mismas reglas de fecha "
            "que una solicitud nueva."
        ),
        request=RescheduleSerializer,
        responses={201: AppointmentSerializer, 409: INVALID_TRANSITION},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(_mine(request.user), pk=pk)
        data = RescheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        new = services.reschedule_appointment(appointment, request.user, data.validated_data)
        return Response(AppointmentSerializer(new).data, status=status.HTTP_201_CREATED)


class AppointmentRateView(APIView):
    @extend_schema(
        summary="Calificar mi asesoría",
        description=(
            "Quien la solicitó la califica de 1 a 5 (`quality_rating`), con un comentario "
            "opcional, después de que el facilitador registra que asistió. Una sola vez: "
            "400 si no asistió o si ya la calificó; 409 si aún no está finalizada."
        ),
        request=RateAppointmentSerializer,
        responses={200: AppointmentSerializer, 409: INVALID_TRANSITION},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(_mine(request.user), pk=pk)
        data = RateAppointmentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.rate_appointment(
            appointment,
            quality_rating=data.validated_data["quality_rating"],
            comment=data.validated_data.get("comment", ""),
        )
        return Response(AppointmentSerializer(_mine(request.user).get(pk=pk)).data)


# --- Librarian (approval) -----------------------------------------------------------------


@extend_schema(
    summary="Bandeja de solicitudes de asesoría",
    description=(
        "La más reciente primero. Filtros: `status`, `topic`, `from` y `to` (por la fecha "
        "asignada, o la deseada mientras está pendiente) y `search` (nombre o correo del "
        "solicitante, o tema)."
    ),
    parameters=[InboxQuerySerializer],
    tags=TAGS,
)
class InboxView(ManageAdvisoriesMixin, ListAPIView):
    serializer_class = ManageAppointmentSerializer

    def get_queryset(self):
        query = InboxQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return selectors.inbox(query.validated_data)


class ManageDetailView(ManageAdvisoriesMixin, APIView):
    @extend_schema(
        summary="Detalle de una solicitud de asesoría",
        responses=ManageAppointmentDetailSerializer,
        tags=TAGS,
    )
    def get(self, request, pk):
        appointment = get_object_or_404(selectors.with_history(selectors.appointments()), pk=pk)
        return Response(ManageAppointmentDetailSerializer(appointment).data)


def _manage_detail(pk):
    appointment = selectors.with_history(selectors.appointments()).get(pk=pk)
    return Response(ManageAppointmentDetailSerializer(appointment).data)


class ApproveView(ManageAdvisoriesMixin, APIView):
    @extend_schema(
        summary="Aprobar y asignar fecha",
        description=(
            "Solo una solicitud pendiente. Fija fecha, hora de inicio y de fin (por defecto "
            "dura `advisory-duration-minutes`), quién la atiende (por defecto, quien aprueba) "
            "y, si es virtual, el enlace (obligatorio). La fecha debe ser hábil, futura, en el "
            "horario de atención, en un periodo académico activo si los hay y sin cruzarse "
            "con otra asesoría aprobada del mismo facilitador (400). Se avisa por correo."
        ),
        request=ApproveSerializer,
        responses={200: ManageAppointmentDetailSerializer, 409: INVALID_TRANSITION},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(AdvisoryAppointment, pk=pk)
        data = ApproveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.approve_appointment(appointment, request.user, **data.validated_data)
        return _manage_detail(pk)


class RejectView(ManageAdvisoriesMixin, APIView):
    @extend_schema(
        summary="Rechazar una solicitud de asesoría",
        description=(
            "Solo una solicitud pendiente. El motivo es obligatorio y se envía por correo. "
            "`reason_category` (opcional por ahora) es la categoría para las estadísticas."
        ),
        request=AdvisoryRejectSerializer,
        responses={200: ManageAppointmentDetailSerializer, 409: INVALID_TRANSITION},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(AdvisoryAppointment, pk=pk)
        data = AdvisoryRejectSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.reject_appointment(appointment, request.user, **data.validated_data)
        return _manage_detail(pk)


class ManageCancelView(ManageAdvisoriesMixin, APIView):
    @extend_schema(
        summary="Cancelar una asesoría (personal)",
        description=(
            "Pendiente o aprobada, en cualquier momento. El motivo es obligatorio. "
            "`reason_category` (opcional por ahora) es la categoría para las estadísticas."
        ),
        request=AdvisoryStaffCancelSerializer,
        responses={200: ManageAppointmentDetailSerializer, 409: INVALID_TRANSITION},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(AdvisoryAppointment, pk=pk)
        data = AdvisoryStaffCancelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.cancel_appointment(
            appointment, request.user, **data.validated_data, by_requester=False
        )
        return _manage_detail(pk)


# --- Facilitator agenda (HU-15) ----------------------------------------------------------


def _attended_by(user):
    return selectors.appointments().filter(facilitator=user)


class AgendaView(APIView):
    @extend_schema(
        summary="Mi agenda de facilitador",
        description=(
            "Asesorías aprobadas o ya registradas que el usuario atiende, por día o por "
            "semana (lunes a domingo). Sin `date` se usa hoy (CA1)."
        ),
        parameters=[AgendaQuerySerializer],
        responses=AgendaResponseSerializer,
        tags=TAGS,
    )
    def get(self, request):
        query = AgendaQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        view = query.validated_data["view"]
        day = query.validated_data.get("date") or timezone.localdate()
        start = day if view == "day" else day - datetime.timedelta(days=day.weekday())
        end = start + datetime.timedelta(days=0 if view == "day" else 6)
        appointments = selectors.facilitator_agenda(request.user, start, end)
        return Response(
            {
                "view": view,
                "start": start,
                "end": end,
                "appointments": AgendaAppointmentSerializer(appointments, many=True).data,
            }
        )


class AgendaAppointmentView(APIView):
    @extend_schema(
        summary="Detalle de una cita de mi agenda",
        description="Datos del solicitante, integrantes y necesidad (CA2).",
        responses=AppointmentDetailSerializer,
        tags=TAGS,
    )
    def get(self, request, pk):
        appointment = get_object_or_404(_attended_by(request.user), pk=pk)
        return Response(AppointmentDetailSerializer(appointment).data)


class AgendaRecordView(APIView):
    @extend_schema(
        summary="Registrar asistencia",
        description=(
            "`attended: true` o `false` (la inasistencia solo queda registrada) y notas en "
            "`result`. Solo después de la hora de inicio (CA3); se puede corregir. La "
            "calificación la da quien solicitó la asesoría (`appointments/{id}/rate/`)."
        ),
        request=RecordAppointmentSerializer,
        responses={200: AppointmentDetailSerializer, 409: INVALID_TRANSITION},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(_attended_by(request.user), pk=pk)
        data = RecordAppointmentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.record_appointment(appointment, request.user, **data.validated_data)
        return Response(AppointmentDetailSerializer(_attended_by(request.user).get(pk=pk)).data)
