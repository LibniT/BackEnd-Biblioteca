"""Space catalog (RF-16 / HU-16), its public listing (HU-17), reservations (HU-18),
their management by the staff (HU-19) and blocks (HU-20).

manage/ (spaces) requires `spaces.manage_spaces` and manage/reservations/ requires
`spaces.manage_reservations`; the public listing only shows active spaces with their
active opening hours.
"""

import calendar
import datetime

from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import (
    ListAPIView,
    ListCreateAPIView,
    RetrieveAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import RequestStatus
from apps.core.permissions import HasPermissionCode
from apps.core.serializers import REQUESTER_FIELDS

from . import availability, selectors, services
from .models import Space, SpaceBlock, SpaceReservation, SpaceSchedule, SpaceStatus
from .serializers import (
    AffectedReservationSerializer,
    AvailabilityDaySerializer,
    AvailabilityQuerySerializer,
    AvailabilityResponseSerializer,
    PublicSpaceListResponseSerializer,
    PublicSpaceSerializer,
    ReservationActionSerializer,
    ReservationCreateForThirdPartySerializer,
    ReservationDetailSerializer,
    ReservationErrorSerializer,
    ReservationInboxQuerySerializer,
    ReservationInboxSerializer,
    ReservationModifySerializer,
    ReservationRejectSerializer,
    ReservationStaffCancelSerializer,
    SpaceBlockConflictSerializer,
    SpaceBlockCreateSerializer,
    SpaceBlockSerializer,
    SpaceBriefSerializer,
    SpacePeriodQuerySerializer,
    SpaceReservationCreateSerializer,
    SpaceReservationSerializer,
    SpaceScheduleSerializer,
    SpaceStatusConflictSerializer,
    SpaceStatusSerializer,
    SpaceWriteSerializer,
)

# Space catalog of HU-16. Seeded by migration spaces.0003.
MANAGE_SPACES = "spaces.manage_spaces"
# Reservation inbox of HU-19/HU-20. Seeded by migration spaces.0002.
MANAGE_RESERVATIONS = "spaces.manage_reservations"

TAGS = ["spaces"]
NO_SPACES_MESSAGE = "En este momento no hay espacios disponibles para reservar."
FUTURE_RESERVATIONS_MESSAGE = (
    "El espacio tiene {count} reserva(s) futura(s). Revísalas antes de dejarlo {status}; "
    "para hacerlo igual, envía de nuevo con confirm=true."
)
BLOCK_AFFECTS_RESERVATIONS_MESSAGE = (
    "El bloqueo afecta {count} reserva(s). Envía confirm=true para aplicarlo y cancelarlas."
)
SPACE_IN_USE_MESSAGE = (
    "No se puede eliminar el espacio porque tiene reservas o bloqueos. "
    "Cámbialo a Inactivo para que deje de ofrecerse."
)


# --- Public catalog --------------------------------------------------------------------


class SpaceListView(APIView):
    """Active spaces a visitor can choose to check availability or reserve (HU-17)."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="spaces_list",
        summary="Espacios disponibles para reservar",
        description=(
            "Lista los espacios activos con su capacidad, fotografía y horario de "
            "funcionamiento. Si no hay ninguno, `spaces` viene vacío y `message` trae el "
            "texto informativo (CU-17, flujo 1.1)."
        ),
        tags=TAGS,
        responses=PublicSpaceListResponseSerializer,
    )
    def get(self, request):
        data = PublicSpaceSerializer(
            selectors.active_spaces(), many=True, context={"request": request}
        ).data
        return Response({"message": None if data else NO_SPACES_MESSAGE, "spaces": data})


@extend_schema(
    summary="Detalle de un espacio",
    description="Responde 404 si el espacio no existe o no está activo.",
    tags=TAGS,
)
class SpaceDetailView(RetrieveAPIView):
    permission_classes = [AllowAny]
    serializer_class = PublicSpaceSerializer

    def get_queryset(self):
        return selectors.active_spaces()


class SpaceAvailabilityView(APIView):
    """Week or month calendar of a space: available, reserved and blocked time (HU-17)."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="spaces_availability",
        summary="Disponibilidad de un espacio por semana o por mes",
        description=(
            "Devuelve un día por fecha con sus franjas `available`, `reserved` o `blocked` "
            "(CA1 y CA2). `view=week` (por defecto) cubre de lunes a domingo de la semana de "
            "`date`; `view=month`, el mes de `date`. Sin `date` se usa hoy. Los festivos, los "
            "días sin atención de la Biblioteca y los días sin horario del espacio vienen con "
            "`is_open: false` y el motivo. No incluye datos de quién reservó ni para qué "
            "(CA3). Responde 404 si el espacio no existe o no está activo."
        ),
        parameters=[
            OpenApiParameter(
                "view", OpenApiTypes.STR, enum=["week", "month"], description="Semana o mes."
            ),
            OpenApiParameter("date", OpenApiTypes.DATE, description="Una fecha del periodo."),
        ],
        responses=AvailabilityResponseSerializer,
        tags=TAGS,
    )
    def get(self, request, pk):
        space = get_object_or_404(selectors.active_spaces(), pk=pk)
        query = AvailabilityQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        view = query.validated_data["view"]
        day = query.validated_data.get("date") or timezone.localdate()
        if view == "week":
            start = day - datetime.timedelta(days=day.weekday())
            end = start + datetime.timedelta(days=6)
        else:
            start = day.replace(day=1)
            end = day.replace(day=calendar.monthrange(day.year, day.month)[1])
        days = availability.get_availability(space, start, end)
        return Response(
            {
                "space": SpaceBriefSerializer(space).data,
                "view": view,
                "start": start,
                "end": end,
                "days": AvailabilityDaySerializer(days, many=True).data,
            }
        )


# --- Administration (HU-16) ------------------------------------------------------------


class ManageSpacesMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_SPACES


@extend_schema_view(
    get=extend_schema(
        summary="Espacios (administración)",
        description="Todos los espacios, en cualquier estado. Filtra con `?status=`.",
        parameters=[
            OpenApiParameter(
                "status", OpenApiTypes.STR, enum=SpaceStatus.values, description="Estado."
            )
        ],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Crear espacio (administración)",
        description=(
            "Envía `multipart/form-data` si incluye fotografía (JPG, PNG o WEBP, máximo "
            "5 MB). El espacio se crea Activo; el estado se cambia con "
            "`POST …/manage/<id>/status/`. Los datos o la imagen inválidos responden 400 "
            "con el mensaje de cada campo (CA2)."
        ),
        tags=TAGS,
    ),
)
class SpaceManageListView(ManageSpacesMixin, ListCreateAPIView):
    serializer_class = SpaceWriteSerializer

    def get_queryset(self):
        spaces = selectors.all_spaces()
        wanted = self.request.query_params.get("status")
        if wanted:
            if wanted not in SpaceStatus.values:
                raise ValidationError(
                    {"status": ["Estado no válido. Usa: " + ", ".join(SpaceStatus.values) + "."]}
                )
            spaces = spaces.filter(status=wanted)
        return spaces


@extend_schema_view(
    get=extend_schema(summary="Detalle de un espacio (administración)", tags=TAGS),
    put=extend_schema(summary="Editar espacio (administración)", tags=TAGS),
    patch=extend_schema(
        summary="Editar parcialmente un espacio (administración)",
        description="Envía `photo` vacío para quitar la fotografía. El estado no se cambia aquí.",
        tags=TAGS,
    ),
    delete=extend_schema(
        summary="Eliminar espacio (administración)",
        description="Responde 400 si el espacio tiene reservas o bloqueos: cámbialo a Inactivo.",
        tags=TAGS,
    ),
)
class SpaceManageDetailView(ManageSpacesMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = SpaceWriteSerializer

    def get_queryset(self):
        return selectors.all_spaces()

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError({"detail": [SPACE_IN_USE_MESSAGE]}) from exc


class SpaceStatusView(ManageSpacesMixin, APIView):
    """Change the status of a space: Activo, En mantenimiento o Inactivo."""

    @extend_schema(
        summary="Cambiar el estado de un espacio (administración)",
        description=(
            "Un espacio en mantenimiento o inactivo deja de aparecer en el catálogo público "
            "y no admite reservas nuevas. Si tiene reservas futuras pendientes, aprobadas o "
            "en curso, responde 409 con la lista y no cambia nada (CA3); para aplicarlo "
            "igual, envía de nuevo con `confirm: true`. Las reservas no se cancelan solas: "
            "se gestionan "
            "desde la gestión de reservas (HU-19)."
        ),
        request=SpaceStatusSerializer,
        responses={200: SpaceWriteSerializer, 409: SpaceStatusConflictSerializer},
        tags=TAGS,
    )
    def post(self, request, pk):
        space = get_object_or_404(Space, pk=pk)
        serializer = SpaceStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["status"]

        if new_status != SpaceStatus.ACTIVE and not serializer.validated_data["confirm"]:
            affected = list(availability.future_reservations(space))
            if affected:
                return Response(
                    {
                        "detail": FUTURE_RESERVATIONS_MESSAGE.format(
                            count=len(affected), status=SpaceStatus(new_status).label.lower()
                        ),
                        "reservations": AffectedReservationSerializer(affected, many=True).data,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

        space.status = new_status
        space.save(update_fields=["status", "updated_at"])
        space = selectors.all_spaces().get(pk=space.pk)
        return Response(SpaceWriteSerializer(space, context={"request": request}).data)


class SpaceScheduleMixin(ManageSpacesMixin):
    serializer_class = SpaceScheduleSerializer

    def get_space(self) -> Space:
        if not hasattr(self, "_space"):
            self._space = get_object_or_404(Space, pk=self.kwargs["space_pk"])
        return self._space

    def get_queryset(self):
        return SpaceSchedule.objects.filter(space=self.get_space()).order_by(
            *selectors.SCHEDULE_ORDERING
        )

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "space": self.get_space()}


@extend_schema_view(
    get=extend_schema(summary="Horarios de un espacio (administración)", tags=TAGS),
    post=extend_schema(
        summary="Agregar horario a un espacio (administración)",
        description=(
            "Rango de funcionamiento para un día de la semana (0 = lunes … 6 = domingo). "
            "La hora de cierre debe ser posterior a la de apertura y dos rangos activos del "
            "mismo día no pueden cruzarse."
        ),
        tags=TAGS,
    ),
)
class SpaceScheduleListView(SpaceScheduleMixin, ListCreateAPIView):
    pagination_class = None  # a few ranges per weekday at most

    def perform_create(self, serializer):
        serializer.save(space=self.get_space())


@extend_schema_view(
    get=extend_schema(summary="Detalle de un horario (administración)", tags=TAGS),
    put=extend_schema(summary="Editar horario (administración)", tags=TAGS),
    patch=extend_schema(summary="Editar parcialmente un horario (administración)", tags=TAGS),
    delete=extend_schema(summary="Eliminar horario (administración)", tags=TAGS),
)
class SpaceScheduleDetailView(SpaceScheduleMixin, RetrieveUpdateDestroyAPIView):
    pass


def _reservation_error_response(result: dict) -> Response:
    """403 for a student; 400 for notice, schedule, past or inactive space; 409 with
    alternatives on a conflict.

    Shared by the request (HU-18) and the staff actions (HU-19)."""
    error_code = result.get("error_code")
    if error_code == "USER_TYPE_NOT_ALLOWED":
        return Response(
            {"detail": result["message"], "error_code": error_code},
            status=status.HTTP_403_FORBIDDEN,
        )
    if error_code == "SCHEDULE_CONFLICT":
        return Response(
            {
                "detail": result["message"],
                "alternative_slots": result.get("alternative_slots", []),
                "error_code": error_code,
            },
            status=status.HTTP_409_CONFLICT,
        )
    return Response(
        {"detail": result.get("message", "Error desconocido"), "error_code": error_code},
        status=status.HTTP_400_BAD_REQUEST,
    )


@extend_schema(
    summary="Crea una reserva de espacio",
    description=(
        "Solo docentes y administrativos (403 para estudiantes). Exige la anticipación "
        "mínima del parámetro general `min-notice-days` (por defecto 3 días; si no, 400 "
        "`TOO_SOON`). La capacidad no limita. Exige `accept_terms: true`; "
        "`additional_requirements` son las novedades y `support_resources` los recursos de "
        "apoyo. Los datos del solicitante que no se envíen se toman del perfil. 409 si hay "
        "conflicto de horario y 201 si se crea. Siempre queda Pendiente: la aprueba el gestor "
        "de espacios."
    ),
    request=SpaceReservationCreateSerializer,
    responses={
        201: SpaceReservationSerializer,
    },
)
class SpaceReservationCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = SpaceReservationCreateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = services.create_space_reservation(
            user=request.user,
            space=serializer.validated_data["space"],
            date=serializer.validated_data["date"],
            start_time=serializer.validated_data["start_time"],
            end_time=serializer.validated_data["end_time"],
            estimated_attendees=serializer.validated_data["estimated_attendees"],
            purpose=serializer.validated_data.get("purpose", ""),
            additional_requirements=serializer.validated_data.get("additional_requirements", ""),
            details={
                field: data[field]
                for field in ["support_resources", *REQUESTER_FIELDS]
                if field in data
            },
        )
        if not result["valid"]:
            return _reservation_error_response(result)
        return Response(
            SpaceReservationSerializer(result["reservation"]).data, status=status.HTTP_201_CREATED
        )


class SpaceReservationCancelView(APIView):
    """The requester cancels their own reservation (HU-18)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Cancelar mi reserva de espacio",
        description=(
            "`request_id` es el id de la solicitud, el mismo de «Mis solicitudes» "
            "(`/api/v1/me/requests/`) y el `request_id` de la respuesta al reservar. Solo "
            "reservas Pendientes (antes del inicio) o Aprobadas (hasta las horas antes del "
            "inicio que fija `cancel-min-hours`, por defecto 24); si no, 400. El "
            "motivo es opcional. Queda en el historial, se libera el horario y se notifica "
            "por correo. Una reserva de otra persona o inexistente responde 404."
        ),
        request=ReservationActionSerializer,
        responses={200: SpaceReservationSerializer, 400: ReservationErrorSerializer},
        tags=TAGS,
    )
    def post(self, request, request_id):
        reservation = get_object_or_404(
            SpaceReservation.objects.select_related("space", "service_request"),
            service_request_id=request_id,
            service_request__requester=request.user,
        )
        serializer = ReservationActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reservation = services.cancel_own_reservation(
            reservation, request.user, serializer.validated_data["reason"]
        )
        return Response(SpaceReservationSerializer(reservation).data)


# --- Reservation management (HU-19) ----------------------------------------------------


class ManageReservationsMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_RESERVATIONS


def _detail_response(request, pk, status_code=status.HTTP_200_OK) -> Response:
    """The reservation read again with its fresh history."""
    reservation = selectors.reservation_detail().get(pk=pk)
    return Response(
        ReservationDetailSerializer(reservation, context={"request": request}).data,
        status=status_code,
    )


ERROR_RESPONSES = {400: ReservationErrorSerializer, 409: ReservationErrorSerializer}


@extend_schema_view(
    get=extend_schema(
        summary="Bandeja de reservas de espacios (administración)",
        description=(
            "Todas las reservas de espacio, las solicitudes más recientes primero. Filtra "
            "por `status`, `space` (id), `date_from` y `date_to` (fecha de la reserva, "
            "AAAA-MM-DD) y `search` (correo, nombres, apellidos o identificación del "
            "solicitante). Un filtro inválido responde 400."
        ),
        parameters=[
            OpenApiParameter(
                "status", OpenApiTypes.STR, enum=RequestStatus.values, description="Estado."
            ),
            OpenApiParameter("space", OpenApiTypes.INT, description="Id del espacio."),
            OpenApiParameter("date_from", OpenApiTypes.DATE, description="Desde esta fecha."),
            OpenApiParameter("date_to", OpenApiTypes.DATE, description="Hasta esta fecha."),
            OpenApiParameter("search", OpenApiTypes.STR, description="Texto a buscar."),
        ],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Crear reserva para un tercero (administración)",
        description=(
            "El personal registra una reserva en nombre de `requester_email` (un usuario "
            "activo, docente o administrativo). Queda Pendiente, sin exigir anticipación, "
            "con el solicitante como dueño y el personal en "
            "`created_by`, y se notifica al solicitante. Responde 400 si el correo no "
            "existe, 403 si es estudiante, y 409 con `alternative_slots` si el horario "
            "choca con otra reserva o un bloqueo."
        ),
        request=ReservationCreateForThirdPartySerializer,
        responses={201: ReservationDetailSerializer, **ERROR_RESPONSES},
        tags=TAGS,
    ),
)
class ReservationInboxView(ManageReservationsMixin, ListAPIView):
    serializer_class = ReservationInboxSerializer

    def get_queryset(self):
        query = ReservationInboxQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return selectors.reservation_inbox(query.validated_data)

    def post(self, request):
        serializer = ReservationCreateForThirdPartySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = services.create_space_reservation(
            user=data["requester"],
            space=data["space"],
            date=data["date"],
            start_time=data["start_time"],
            end_time=data["end_time"],
            estimated_attendees=data["estimated_attendees"],
            purpose=data["purpose"],
            additional_requirements=data["additional_requirements"],
            created_by=request.user,
        )
        if not result["valid"]:
            return _reservation_error_response(result)
        return _detail_response(request, result["reservation"].pk, status.HTTP_201_CREATED)


@extend_schema_view(
    get=extend_schema(
        summary="Detalle de una reserva (administración)",
        description="Datos del espacio y del solicitante, y el historial de estados.",
        tags=TAGS,
    ),
    patch=extend_schema(
        summary="Modificar reserva (administración)",
        description=(
            "Cambia espacio, fecha, horas, propósito, asistentes o requerimientos (envía "
            "solo lo que cambia) de una reserva Pendiente, Aprobada, En curso o con nueva "
            "fecha propuesta; conserva su estado. Si cambia el espacio, la fecha, las horas "
            "o los asistentes se valida de nuevo el horario: 409 con "
            "`alternative_slots` si hay conflicto. Queda en el historial y se notifica al "
            "solicitante."
        ),
        request=ReservationModifySerializer,
        responses={200: ReservationDetailSerializer, **ERROR_RESPONSES},
        tags=TAGS,
    ),
)
class ReservationManageDetailView(ManageReservationsMixin, RetrieveAPIView):
    serializer_class = ReservationDetailSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return selectors.reservation_detail()

    def patch(self, request, pk):
        reservation = self.get_object()
        serializer = ReservationModifySerializer(
            data=request.data, context={"reservation": reservation}
        )
        serializer.is_valid(raise_exception=True)
        changes = dict(serializer.validated_data)
        reason = changes.pop("reason", "")
        result = services.modify_space_reservation(reservation, request.user, changes, reason)
        if not result["valid"]:
            return _reservation_error_response(result)
        return _detail_response(request, pk)


class ReservationActionView(ManageReservationsMixin, APIView):
    """Base of approve / reject / cancel: runs `perform()` on the reservation."""

    input_serializer = ReservationActionSerializer

    def perform(self, reservation, actor, reason: str, reason_category: str = "") -> dict | None:
        raise NotImplementedError

    def post(self, request, pk):
        reservation = get_object_or_404(selectors.reservation_detail(), pk=pk)
        serializer = self.input_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = self.perform(reservation, request.user, **serializer.validated_data)
        if result is not None and not result["valid"]:
            return _reservation_error_response(result)
        return _detail_response(request, pk)


@extend_schema(
    summary="Aprobar reserva (administración)",
    description=(
        "Pendiente o con nueva fecha propuesta → Aprobada. El motivo es opcional. Se valida "
        "otra vez el horario (otra reserva o un bloqueo pudo ocuparlo): 409 por conflicto. "
        "Queda en el historial y se notifica al "
        "solicitante. Otro estado responde 400."
    ),
    request=ReservationActionSerializer,
    responses={200: ReservationDetailSerializer, **ERROR_RESPONSES},
    tags=TAGS,
)
class ReservationApproveView(ReservationActionView):
    def perform(self, reservation, actor, reason, reason_category=""):
        return services.approve_reservation(reservation, actor, reason)


@extend_schema(
    summary="Rechazar reserva (administración)",
    description=(
        "Pendiente → Rechazada, con motivo obligatorio. Cierra la solicitud, queda en el "
        "historial y se notifica al solicitante. Sin motivo u otro estado responde 400. "
        "`reason_category` (opcional por ahora) es la categoría para las estadísticas."
    ),
    request=ReservationRejectSerializer,
    responses={200: ReservationDetailSerializer},
    tags=TAGS,
)
class ReservationRejectView(ReservationActionView):
    input_serializer = ReservationRejectSerializer

    def perform(self, reservation, actor, reason, reason_category=""):
        services.reject_reservation(reservation, actor, reason, reason_category)


@extend_schema(
    summary="Cancelar reserva (administración)",
    description=(
        "Pendiente, Aprobada, En curso o con nueva fecha propuesta → Cancelada, con motivo "
        "obligatorio. Cierra la solicitud, queda en el historial y se notifica al "
        "solicitante. Sin motivo, otro estado o una reserva que ya terminó responde 400. "
        "`reason_category` (opcional por ahora) es la categoría para las estadísticas."
    ),
    request=ReservationStaffCancelSerializer,
    responses={200: ReservationDetailSerializer},
    tags=TAGS,
)
class ReservationCancelView(ReservationActionView):
    input_serializer = ReservationStaffCancelSerializer

    def perform(self, reservation, actor, reason, reason_category=""):
        services.cancel_reservation(reservation, actor, reason, reason_category=reason_category)


# --- Blocks (HU-20) --------------------------------------------------------------------


class SpaceBlockListCreateView(ManageReservationsMixin, ListAPIView):
    """List the blocks in force (GET) and block a space for some hours, a day or a range
    of days (POST)."""

    serializer_class = SpaceBlockSerializer

    @extend_schema(
        summary="Bloqueos vigentes (administración)",
        description=(
            "Bloqueos que no se han quitado, el de inicio más reciente primero. Filtra por "
            "`space` (id) y por `date_from` y `date_to` (AAAA-MM-DD): aparece cada bloqueo "
            "con algún día dentro de ese rango. Un filtro inválido responde 400."
        ),
        parameters=[
            OpenApiParameter("space", OpenApiTypes.INT, description="Id del espacio."),
            OpenApiParameter("date_from", OpenApiTypes.DATE, description="Desde esta fecha."),
            OpenApiParameter("date_to", OpenApiTypes.DATE, description="Hasta esta fecha."),
        ],
        tags=TAGS,
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        query = SpacePeriodQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return selectors.current_blocks(query.validated_data)

    @extend_schema(
        summary="Bloquear un espacio (administración)",
        description=(
            "Bloquea el espacio entre `start_date` y `end_date`: los días completos o, con "
            "`start_time` y `end_time`, solo esa franja cada día. Si el bloqueo afecta "
            "reservas pendientes, aprobadas o en curso, responde 409 con la lista y no "
            "cambia nada (CA1); para aplicarlo igual, envía de nuevo con `confirm: true`: "
            "se crea el bloqueo y se cancelan esas reservas con el motivo del bloqueo, "
            "dejando historial y notificando a cada solicitante (CA2). Sin reservas "
            "afectadas, el bloqueo se crea directamente (CA3). Datos inválidos: 400."
        ),
        request=SpaceBlockCreateSerializer,
        responses={
            201: SpaceBlockSerializer,
            400: OpenApiResponse(
                description="Datos inválidos: un mensaje en español por cada campo con error."
            ),
            409: SpaceBlockConflictSerializer,
        },
        tags=TAGS,
    )
    def post(self, request):
        serializer = SpaceBlockCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        period = (
            data["space"],
            data["start_date"],
            data["end_date"],
            data["start_time"],
            data["end_time"],
        )

        if not data["confirm"]:
            affected = list(selectors.affected_reservations(*period))
            if affected:
                return Response(
                    {
                        "detail": BLOCK_AFFECTS_RESERVATIONS_MESSAGE.format(count=len(affected)),
                        "confirm_required": True,
                        "affected_reservations": AffectedReservationSerializer(
                            affected, many=True
                        ).data,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

        block, cancelled = services.create_space_block(
            *period, reason=data["reason"], actor=request.user
        )
        return Response(
            SpaceBlockSerializer(block, context={"cancelled_reservations": cancelled}).data,
            status=status.HTTP_201_CREATED,
        )


class SpaceBlockCancelView(ManageReservationsMixin, APIView):
    @extend_schema(
        summary="Quitar un bloqueo (administración)",
        description=(
            "El bloqueo no se borra: queda cancelado con el motivo (`reason`, obligatorio) "
            "y quien lo quitó, y sus franjas vuelven a estar disponibles. Las reservas que "
            "canceló al crearse no se restauran. Responde 400 sin motivo, si ya estaba "
            "cancelado o si ya terminó."
        ),
        request=ReservationActionSerializer,
        responses={200: SpaceBlockSerializer},
        tags=TAGS,
    )
    def post(self, request, pk):
        block = get_object_or_404(SpaceBlock, pk=pk)
        serializer = ReservationActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        block = services.cancel_space_block(
            block, serializer.validated_data["reason"], request.user
        )
        return Response(SpaceBlockSerializer(block).data)
