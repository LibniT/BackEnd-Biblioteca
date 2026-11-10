"""Advisories API (RF-13, RF-14, RF-15).

manage/ requires `advisories.manage_advisories` (HU-13). Booking needs an
authenticated user (HU-14) and the agenda only shows the facilitator's own
appointments (HU-15).
"""

import datetime

from django.db import transaction
from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode

from . import selectors, services
from .models import AdvisoryAppointment, AdvisorySchedule, AdvisoryScheduleException, AdvisoryTopic
from .serializers import (
    AdvisoryExceptionSerializer,
    AdvisoryScheduleSerializer,
    AdvisoryTopicSerializer,
    AgendaAppointmentSerializer,
    AgendaQuerySerializer,
    AgendaResponseSerializer,
    AppointmentDetailSerializer,
    AppointmentSerializer,
    AvailableSlotSerializer,
    BookAppointmentSerializer,
    PublicTopicSerializer,
    RecordAppointmentSerializer,
    RescheduleSerializer,
    SlotListResponseSerializer,
    SlotQuerySerializer,
)

# Configuration of topics, schedules and exceptions (HU-13). Seeded by advisories.0003.
MANAGE_ADVISORIES = "advisories.manage_advisories"

TAGS = ["advisories"]
DEFAULT_SLOT_DAYS = 30
MAX_SLOT_DAYS = 92
NO_SLOTS_MESSAGE = "No hay franjas con cupo para este tema en esas fechas."
RANGE_MESSAGE = "El rango no puede superar {days} días."
TOPIC_IN_USE_MESSAGE = "El tema tiene jornadas: desactívalo en lugar de eliminarlo."
SCHEDULE_IN_USE_MESSAGE = "La jornada tiene citas registradas: desactívala en lugar de eliminarla."


# --- Configuration (HU-13) ---------------------------------------------------------------


class ManageAdvisoriesMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_ADVISORIES


def _destroy_or_400(instance, message):
    try:
        instance.delete()
    except ProtectedError as exc:
        raise ValidationError({"detail": [message]}) from exc


@extend_schema_view(
    get=extend_schema(
        summary="Temas de asesoría (administración)",
        parameters=[
            OpenApiParameter(
                "search",
                str,
                description="Texto a buscar en el nombre, la descripción o el nombre del "
                "facilitador de sus jornadas.",
            )
        ],
        tags=TAGS,
    ),
    post=extend_schema(summary="Crear tema de asesoría", tags=TAGS),
)
class TopicManageListView(ManageAdvisoriesMixin, ListCreateAPIView):
    serializer_class = AdvisoryTopicSerializer

    def get_queryset(self):
        topics = AdvisoryTopic.objects.order_by("name")
        term = self.request.query_params.get("search", "").strip()
        if not term:
            return topics
        by_facilitator = AdvisorySchedule.objects.filter(
            Q(facilitator__first_name__icontains=term) | Q(facilitator__last_name__icontains=term)
        ).values("topic")
        return topics.filter(
            Q(name__icontains=term) | Q(description__icontains=term) | Q(pk__in=by_facilitator)
        )


@extend_schema_view(
    get=extend_schema(summary="Detalle de tema (administración)", tags=TAGS),
    put=extend_schema(summary="Editar tema", tags=TAGS),
    patch=extend_schema(summary="Editar parcialmente un tema", tags=TAGS),
    delete=extend_schema(
        summary="Eliminar tema",
        description="Responde 400 si el tema tiene jornadas: desactívalo.",
        tags=TAGS,
    ),
)
class TopicManageDetailView(ManageAdvisoriesMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = AdvisoryTopicSerializer
    queryset = AdvisoryTopic.objects.all()

    def perform_destroy(self, instance):
        _destroy_or_400(instance, TOPIC_IN_USE_MESSAGE)


def _schedules():
    return AdvisorySchedule.objects.select_related("topic", "facilitator").prefetch_related("days")


@extend_schema_view(
    get=extend_schema(
        summary="Jornadas de asesoría (administración)",
        parameters=[
            OpenApiParameter("topic", OpenApiTypes.INT, description="Filtra por tema."),
        ],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Crear jornada",
        description=(
            "Al guardar una jornada válida se generan sus franjas (CA1). Si se cruza con otra "
            "jornada activa del mismo facilitador responde 400 pidiendo ajustarla (CA2)."
        ),
        tags=TAGS,
    ),
)
class ScheduleManageListView(ManageAdvisoriesMixin, ListCreateAPIView):
    serializer_class = AdvisoryScheduleSerializer

    def get_queryset(self):
        schedules = _schedules()
        topic = self.request.query_params.get("topic")
        if topic and topic.isdigit():
            schedules = schedules.filter(topic_id=topic)
        return schedules


@extend_schema_view(
    get=extend_schema(summary="Detalle de jornada (administración)", tags=TAGS),
    put=extend_schema(
        summary="Editar jornada",
        description=(
            "Regenera las franjas: solo cambian las que no tienen citas. Las citas agendadas "
            "que quedan fuera vienen en `appointments_to_review`."
        ),
        tags=TAGS,
    ),
    patch=extend_schema(summary="Editar parcialmente una jornada", tags=TAGS),
    delete=extend_schema(
        summary="Eliminar jornada",
        description="Responde 400 si tiene citas: desactívala (`is_active: false`).",
        tags=TAGS,
    ),
)
class ScheduleManageDetailView(ManageAdvisoriesMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = AdvisoryScheduleSerializer

    def get_queryset(self):
        return _schedules()

    def perform_destroy(self, instance):
        _destroy_or_400(instance, SCHEDULE_IN_USE_MESSAGE)


class ExceptionMixin(ManageAdvisoriesMixin):
    serializer_class = AdvisoryExceptionSerializer
    pagination_class = None  # a handful of dates per schedule

    def get_schedule(self) -> AdvisorySchedule:
        if not hasattr(self, "_schedule"):
            self._schedule = get_object_or_404(AdvisorySchedule, pk=self.kwargs["schedule_pk"])
        return self._schedule

    def get_queryset(self):
        return AdvisoryScheduleException.objects.filter(schedule=self.get_schedule())

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "schedule": self.get_schedule()}

    @transaction.atomic
    def _save_and_regenerate(self, serializer, **extra):
        exception = serializer.save(**extra)
        exception.slots_to_review = services.generate_slots(self.get_schedule())


@extend_schema_view(
    get=extend_schema(summary="Excepciones de una jornada", tags=TAGS),
    post=extend_schema(
        summary="Agregar excepción a una jornada",
        description=(
            "Las franjas libres de esa fecha (o de ese horario) dejan de ofrecerse. Las que "
            "ya tienen citas no se tocan: vienen en `appointments_to_review` (CA3)."
        ),
        tags=TAGS,
    ),
)
class ExceptionListView(ExceptionMixin, ListCreateAPIView):
    def perform_create(self, serializer):
        self._save_and_regenerate(serializer, schedule=self.get_schedule())


@extend_schema_view(
    get=extend_schema(summary="Detalle de excepción", tags=TAGS),
    put=extend_schema(summary="Editar excepción", tags=TAGS),
    patch=extend_schema(summary="Editar parcialmente una excepción", tags=TAGS),
    delete=extend_schema(
        summary="Eliminar excepción", description="Las franjas vuelven a ofrecerse.", tags=TAGS
    ),
)
class ExceptionDetailView(ExceptionMixin, RetrieveUpdateDestroyAPIView):
    def perform_update(self, serializer):
        self._save_and_regenerate(serializer)

    @transaction.atomic
    def perform_destroy(self, instance):
        instance.delete()
        services.generate_slots(self.get_schedule())


# --- Booking (HU-14) ---------------------------------------------------------------------


@extend_schema(summary="Temas de asesoría disponibles", tags=TAGS)
class TopicListView(ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = PublicTopicSerializer
    pagination_class = None
    queryset = AdvisoryTopic.objects.filter(is_active=True).order_by("name")


class TopicSlotsView(APIView):
    @extend_schema(
        summary="Franjas con cupo de un tema",
        description=(
            "Franjas futuras activas con cupo entre `from` y `to` (por defecto, los próximos "
            f"{DEFAULT_SLOT_DAYS} días; máximo {MAX_SLOT_DAYS}). Si no hay ninguna, `slots` "
            "viene vacío con `message` y `suggestions`: la próxima fecha con cupo de este tema "
            "y otros temas con cupo (CA4)."
        ),
        parameters=[
            OpenApiParameter("from", OpenApiTypes.DATE, description="Desde (AAAA-MM-DD)."),
            OpenApiParameter("to", OpenApiTypes.DATE, description="Hasta (AAAA-MM-DD)."),
        ],
        responses=SlotListResponseSerializer,
        tags=TAGS,
    )
    def get(self, request, pk):
        topic = get_object_or_404(AdvisoryTopic, pk=pk, is_active=True)
        query = SlotQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        today = timezone.localdate()
        start = max(query.validated_data.get("from") or today, today)
        end = query.validated_data.get("to") or start + datetime.timedelta(days=DEFAULT_SLOT_DAYS)
        if end < start:
            raise ValidationError({"to": ["La fecha final no puede ser anterior a la inicial."]})
        if (end - start).days > MAX_SLOT_DAYS:
            raise ValidationError({"to": [RANGE_MESSAGE.format(days=MAX_SLOT_DAYS)]})

        slots = AvailableSlotSerializer(
            selectors.available_slots(topic, start, end), many=True
        ).data
        suggestions = None
        if not slots:
            suggestions = {
                "next_date": selectors.next_available_date(topic, end),
                "other_topics": selectors.topics_with_places(exclude=topic),
            }
        return Response(
            {
                "topic": PublicTopicSerializer(topic).data,
                "start": start,
                "end": end,
                "slots": slots,
                "message": None if slots else NO_SLOTS_MESSAGE,
                "suggestions": suggestions,
            }
        )


def _my_appointments(user):
    return AdvisoryAppointment.objects.filter(service_request__requester=user).select_related(
        "service_request", "slot__schedule__topic", "slot__schedule__facilitator"
    )


@extend_schema_view(
    get=extend_schema(summary="Mis citas de asesoría", tags=TAGS),
    post=extend_schema(
        summary="Agendar una asesoría",
        description=(
            "Reserva un cupo de la franja y envía el correo de confirmación (CA1). Si la "
            "franja se ocupó mientras reservabas responde 409 pidiendo elegir otra (CA2)."
        ),
        request=BookAppointmentSerializer,
        responses={201: AppointmentSerializer},
        tags=TAGS,
    ),
)
class AppointmentListView(ListAPIView):
    serializer_class = AppointmentSerializer

    def get_queryset(self):
        return _my_appointments(self.request.user).order_by(
            "-slot__date", "-slot__start_time", "-pk"
        )

    def post(self, request):
        data = BookAppointmentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        appointment = services.book_appointment(
            data.validated_data["slot"], request.user, data.validated_data["need_description"]
        )
        return Response(AppointmentSerializer(appointment).data, status=status.HTTP_201_CREATED)


class AppointmentCancelView(APIView):
    @extend_schema(
        summary="Cancelar mi cita",
        description=(
            "Libera el cupo y avisa por correo. Solo hasta las horas antes de la cita que "
            "fija el parámetro general `cancel-min-hours` (por defecto 2); después responde "
            "400 (CA3)."
        ),
        request=None,
        responses=AppointmentSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(_my_appointments(request.user), pk=pk)
        services.cancel_appointment(appointment, request.user)
        return Response(AppointmentSerializer(_my_appointments(request.user).get(pk=pk)).data)


class AppointmentRescheduleView(APIView):
    @extend_schema(
        summary="Reprogramar mi cita",
        description=(
            "Cancela la cita y reserva la nueva franja en una sola operación: si la nueva no "
            "está disponible, la cita original se conserva (409 si se ocupó). Aplica el mismo "
            "plazo que la cancelación."
        ),
        request=RescheduleSerializer,
        responses={201: AppointmentSerializer},
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(_my_appointments(request.user), pk=pk)
        data = RescheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        new = services.reschedule_appointment(
            appointment, data.validated_data["slot"], request.user
        )
        return Response(AppointmentSerializer(new).data, status=status.HTTP_201_CREATED)


# --- Facilitator agenda (HU-15) ----------------------------------------------------------


def _facilitator_appointments(user):
    return AdvisoryAppointment.objects.filter(slot__schedule__facilitator=user).select_related(
        "service_request__requester", "slot__schedule__topic"
    )


class AgendaView(APIView):
    @extend_schema(
        summary="Mi agenda de facilitador",
        description=(
            "Citas agendadas o ya registradas de las jornadas del usuario, por día o por "
            "semana (lunes a domingo). Sin `date` se usa hoy (CA1)."
        ),
        parameters=[
            OpenApiParameter("view", OpenApiTypes.STR, enum=["day", "week"]),
            OpenApiParameter("date", OpenApiTypes.DATE),
        ],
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
        description="Nombre, correo, programa y necesidad del solicitante (CA2).",
        responses=AppointmentDetailSerializer,
        tags=TAGS,
    )
    def get(self, request, pk):
        appointment = get_object_or_404(_facilitator_appointments(request.user), pk=pk)
        return Response(AppointmentDetailSerializer(appointment).data)


class AgendaRecordView(APIView):
    @extend_schema(
        summary="Registrar resultado o inasistencia",
        description=(
            "`attended: true` con las notas en `result`, o `attended: false` para la "
            "inasistencia. Solo después de la hora de inicio (CA3)."
        ),
        request=RecordAppointmentSerializer,
        responses=AppointmentDetailSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        appointment = get_object_or_404(_facilitator_appointments(request.user), pk=pk)
        data = RecordAppointmentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.record_appointment(
            appointment,
            request.user,
            attended=data.validated_data["attended"],
            result=data.validated_data.get("result", ""),
        )
        appointment = _facilitator_appointments(request.user).get(pk=pk)
        return Response(AppointmentDetailSerializer(appointment).data)
