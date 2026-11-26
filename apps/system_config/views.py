"""General parameters of the system (RF-28 / HU-28).

Academic periods, holidays and opening hours can be read by anyone (the portal and
the scheduling forms need them); creating, editing or deleting them, and everything
about the general parameters, requires `system_config.manage_parameters`.
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import DayOfWeek
from apps.core.permissions import HasPermissionCode, PublicReadOrHasPermissionCode

from . import business_days
from .models import AcademicPeriod, AttentionSchedule, GeneralParameter, Holiday
from .serializers import (
    AcademicPeriodSerializer,
    AttentionScheduleSerializer,
    CalendarCheckQuerySerializer,
    CalendarCheckSerializer,
    GeneralParameterSerializer,
    HolidayQuerySerializer,
    HolidaySerializer,
    RulesSerializer,
)

# Permission code (lives in core_permission, seeded by migration system_config.0002).
MANAGE_PARAMETERS = "system_config.manage_parameters"

TAGS = ["config"]
WRITE_NOTE = " Crear, editar o eliminar requiere el permiso `system_config.manage_parameters`."


# Reading these catalogs needs no session (PublicReadOrHasPermissionCode); without this
# the schema would ask for a token on the GETs.
PUBLIC_READ: list = []


class PublicCatalogMixin:
    """Anyone reads; only users with `system_config.manage_parameters` write."""

    permission_classes = [PublicReadOrHasPermissionCode]
    required_permission = MANAGE_PARAMETERS


class ManageParametersMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_PARAMETERS


def _bool_param(request, name: str) -> bool | None:
    raw = request.query_params.get(name)
    if raw is None or raw == "":
        return None
    lowered = raw.lower()
    if lowered in ("true", "1"):
        return True
    if lowered in ("false", "0"):
        return False
    raise ValidationError({name: [f"`{name}` debe ser true o false."]})


def _int_param(request, name: str, minimum: int, maximum: int) -> int | None:
    raw = request.query_params.get(name)
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except ValueError:
        value = None
    if value is None or not minimum <= value <= maximum:
        raise ValidationError({name: [f"`{name}` debe ser un número entre {minimum} y {maximum}."]})
    return value


IS_ACTIVE_PARAMETER = OpenApiParameter(
    "is_active", OpenApiTypes.BOOL, description="Filtra por estado: true (activos) o false."
)


# --- Academic periods ------------------------------------------------------------------


@extend_schema_view(
    get=extend_schema(
        auth=PUBLIC_READ,
        summary="Periodos académicos",
        description="Lista los periodos académicos, el más reciente primero." + WRITE_NOTE,
        parameters=[IS_ACTIVE_PARAMETER],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Crear periodo académico",
        description=(
            "La fecha de fin no puede ser anterior a la de inicio y dos periodos activos no "
            "pueden cruzarse."
        ),
        tags=TAGS,
    ),
)
class AcademicPeriodListView(PublicCatalogMixin, ListCreateAPIView):
    serializer_class = AcademicPeriodSerializer

    def get_queryset(self):
        periods = AcademicPeriod.objects.all()
        is_active = _bool_param(self.request, "is_active")
        if is_active is not None:
            periods = periods.filter(is_active=is_active)
        return periods.order_by("-start_date", "-pk")


@extend_schema_view(
    get=extend_schema(auth=PUBLIC_READ, summary="Detalle de un periodo académico", tags=TAGS),
    put=extend_schema(summary="Editar periodo académico", tags=TAGS),
    patch=extend_schema(summary="Editar parcialmente un periodo académico", tags=TAGS),
    delete=extend_schema(summary="Eliminar periodo académico", tags=TAGS),
)
class AcademicPeriodDetailView(PublicCatalogMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = AcademicPeriodSerializer
    queryset = AcademicPeriod.objects.all()


# --- Holidays --------------------------------------------------------------------------


@extend_schema_view(
    get=extend_schema(
        auth=PUBLIC_READ,
        summary="Días festivos",
        description=(
            "Lista los festivos en orden de fecha. `?year=` filtra por año; `?from=` y `?to=` "
            "por rango (AAAA-MM-DD). Ningún módulo ofrece reservas ni citas en un festivo "
            "(CA3)." + WRITE_NOTE
        ),
        parameters=[
            OpenApiParameter("year", OpenApiTypes.INT, description="Año, p. ej. 2026."),
            OpenApiParameter("from", OpenApiTypes.DATE, description="Desde esta fecha."),
            OpenApiParameter("to", OpenApiTypes.DATE, description="Hasta esta fecha."),
        ],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Registrar día festivo",
        description="Solo puede haber un festivo por fecha.",
        tags=TAGS,
    ),
)
class HolidayListView(PublicCatalogMixin, ListCreateAPIView):
    serializer_class = HolidaySerializer

    def get_queryset(self):
        query = HolidayQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        holidays = Holiday.objects.all()
        if filters.get("year") is not None:
            holidays = holidays.filter(date__year=filters["year"])
        if filters.get("from") is not None:
            holidays = holidays.filter(date__gte=filters["from"])
        if filters.get("to") is not None:
            holidays = holidays.filter(date__lte=filters["to"])
        return holidays.order_by("date")


@extend_schema_view(
    get=extend_schema(auth=PUBLIC_READ, summary="Detalle de un día festivo", tags=TAGS),
    put=extend_schema(summary="Editar día festivo", tags=TAGS),
    patch=extend_schema(summary="Editar parcialmente un día festivo", tags=TAGS),
    delete=extend_schema(summary="Eliminar día festivo", tags=TAGS),
)
class HolidayDetailView(PublicCatalogMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = HolidaySerializer
    queryset = Holiday.objects.all()


# --- Attention schedule ----------------------------------------------------------------


@extend_schema_view(
    get=extend_schema(
        auth=PUBLIC_READ,
        summary="Horario de atención de la Biblioteca",
        description=(
            "Rangos de atención por día de la semana (0 = lunes … 6 = domingo). Mientras no "
            "haya ninguno activo, se consideran hábiles de lunes a viernes." + WRITE_NOTE
        ),
        parameters=[
            OpenApiParameter(
                "day_of_week", OpenApiTypes.INT, description="Día: 0 (lunes) a 6 (domingo)."
            ),
            IS_ACTIVE_PARAMETER,
        ],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Agregar rango de atención",
        description=(
            "La hora de cierre debe ser posterior a la de apertura y dos rangos activos del "
            "mismo día no pueden cruzarse."
        ),
        tags=TAGS,
    ),
)
class AttentionScheduleListView(PublicCatalogMixin, ListCreateAPIView):
    serializer_class = AttentionScheduleSerializer
    pagination_class = None  # at most a few ranges per weekday

    def get_queryset(self):
        schedules = AttentionSchedule.objects.all()
        day = _int_param(self.request, "day_of_week", 0, 6)
        if day is not None:
            schedules = schedules.filter(day_of_week=day)
        is_active = _bool_param(self.request, "is_active")
        if is_active is not None:
            schedules = schedules.filter(is_active=is_active)
        return schedules.order_by("day_of_week", "opening_time")


@extend_schema_view(
    get=extend_schema(auth=PUBLIC_READ, summary="Detalle de un rango de atención", tags=TAGS),
    put=extend_schema(summary="Editar rango de atención", tags=TAGS),
    patch=extend_schema(summary="Editar parcialmente un rango de atención", tags=TAGS),
    delete=extend_schema(summary="Eliminar rango de atención", tags=TAGS),
)
class AttentionScheduleDetailView(PublicCatalogMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = AttentionScheduleSerializer
    queryset = AttentionSchedule.objects.all()


# --- General parameters ----------------------------------------------------------------


@extend_schema_view(
    get=extend_schema(
        summary="Parámetros generales (administración)",
        description="Reglas institucionales configurables, ordenadas por código.",
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Crear parámetro general (administración)",
        description=(
            "`value` se envía como texto y debe corresponder a `data_type` (STRING, INTEGER, "
            "DECIMAL, BOOLEAN, DATE o TIME); si no, responde 400 indicando el formato esperado."
        ),
        tags=TAGS,
    ),
)
class GeneralParameterListView(ManageParametersMixin, ListCreateAPIView):
    serializer_class = GeneralParameterSerializer
    queryset = GeneralParameter.objects.order_by("code")


@extend_schema_view(
    get=extend_schema(summary="Detalle de un parámetro general (administración)", tags=TAGS),
    put=extend_schema(summary="Editar parámetro general (administración)", tags=TAGS),
    patch=extend_schema(
        summary="Editar parcialmente un parámetro general (administración)",
        description="El código no se puede cambiar.",
        tags=TAGS,
    ),
    delete=extend_schema(
        summary="Eliminar parámetro general (administración)",
        description="Los módulos que lo usan vuelven a su valor por defecto.",
        tags=TAGS,
    ),
)
class GeneralParameterDetailView(ManageParametersMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = GeneralParameterSerializer
    queryset = GeneralParameter.objects.all()
    lookup_field = "code"


# --- Business-day check ----------------------------------------------------------------


class CalendarCheckView(APIView):
    """Is this date (and time) usable to schedule something? (RF-28 / HU-28)."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="config_calendar_check",
        summary="Verificar si una fecha es hábil",
        description=(
            "Aplica las mismas reglas que usan los módulos al agendar: la fecha no puede ser "
            "festivo y la Biblioteca debe atender ese día de la semana; si se envía `time`, "
            "debe caer dentro del horario de atención. Sirve para que el frontend deshabilite "
            "fechas y avise antes de enviar una solicitud. Si la fecha no es hábil, "
            "`next_business_day` sugiere la siguiente."
        ),
        parameters=[
            OpenApiParameter(
                "date", OpenApiTypes.DATE, required=True, description="Fecha a verificar."
            ),
            OpenApiParameter("time", OpenApiTypes.TIME, description="Hora a verificar (HH:MM)."),
        ],
        responses=CalendarCheckSerializer,
        tags=TAGS,
    )
    def get(self, request):
        query = CalendarCheckQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        day = query.validated_data["date"]
        time = query.validated_data.get("time")

        holiday = Holiday.objects.filter(date=day).first()
        attends_that_day = day.weekday() in business_days.business_weekdays()
        is_business_day = attends_that_day and holiday is None
        within_hours = (
            business_days.is_within_attention_hours(day, time) if time is not None else None
        )

        message = None
        if holiday is not None:
            message = f"El {day:%Y-%m-%d} es festivo ({holiday.name})."
        elif not attends_that_day:
            day_name = DayOfWeek(day.weekday()).label.lower()
            message = f"La Biblioteca no atiende los días {day_name}."
        elif within_hours is False:
            message = "La hora está fuera del horario de atención de ese día."

        return Response(
            {
                "date": day,
                "day_of_week": day.weekday(),
                "is_business_day": is_business_day,
                "holiday": {"date": holiday.date, "name": holiday.name} if holiday else None,
                "time": time,
                "is_within_attention_hours": within_hours,
                "next_business_day": (
                    day if is_business_day else business_days.next_business_day(day)
                ),
                "is_valid": is_business_day and within_hours is not False,
                "message": message,
            }
        )


class RulesView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="config_rules",
        summary="Plazos de las solicitudes",
        description=(
            "Los plazos vigentes, para mostrarlos en los formularios: días de anticipación, "
            "horas antes para cancelar, las horas y días de los préstamos de tablet, la "
            "duración y el cupo de una asesoría y la vigencia del QR de asistencia. Público y "
            "de solo lectura; se cambian en `config/parameters/`."
        ),
        responses=RulesSerializer,
        tags=TAGS,
    )
    def get(self, request):
        # Those apps depend on this one: imported here to avoid a cycle.
        from apps.advisories import services as advisories
        from apps.core import attendance
        from apps.tablets import selectors as tablets

        return Response(
            {
                "min_notice_days": business_days.min_notice_days(),
                "cancel_min_hours": business_days.cancel_hours(),
                "tablet_loan_hours": tablets.loan_hours(),
                "tablet_max_loan_hours": tablets.max_loan_hours(),
                "tablet_max_days_ahead": tablets.max_days_ahead(),
                "tablet_pickup_minutes": tablets.pickup_minutes(),
                "advisory_duration_minutes": advisories.duration_minutes(),
                "advisory_max_group": advisories.max_group_size(),
                "attendance_qr_hours": attendance.qr_hours(),
            }
        )
