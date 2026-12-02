"""Tablets API (RF-21 to RF-24).

manage/ and incidents/ require `tablets.manage_loans` (the "Responsable de
préstamos" role); availability and loans/ need an authenticated user.
"""

from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveUpdateAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode
from apps.core.serializers import REQUESTER_FIELDS

from . import selectors, services
from .models import IncidentType, LoanIncident, OperationalStatus, Tablet, TabletLoan
from .serializers import (
    CancelLoanSerializer,
    DeliverSerializer,
    IncidentQuerySerializer,
    IncidentSerializer,
    LoanRequestSerializer,
    LoanSerializer,
    NoTabletSerializer,
    ReturnSerializer,
    StaffCancelLoanSerializer,
    StaffLoanQuerySerializer,
    StaffLoanSerializer,
    TabletAvailabilityQuerySerializer,
    TabletAvailabilityResponseSerializer,
    TabletSerializer,
)

# Inventory, deliveries, returns and incidents (HU-21, HU-23, HU-24). Seeded by tablets.0002.
MANAGE_LOANS = services.MANAGE_LOANS

TAGS = ["tablets"]
CLOSED_DAY_MESSAGE = "La Biblioteca no presta tablets ese día o ya no quedan franjas."


class ManageLoansMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_LOANS


# --- Inventory (HU-21) -------------------------------------------------------------------


@extend_schema_view(
    get=extend_schema(
        summary="Inventario de tablets",
        parameters=[
            OpenApiParameter(
                "status",
                OpenApiTypes.STR,
                enum=OperationalStatus.values,
                description="Estado operativo.",
            ),
            OpenApiParameter(
                "search",
                OpenApiTypes.STR,
                description="Código interno o serial (o parte de ellos), sin importar mayúsculas.",
            ),
        ],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Registrar tablet",
        description="Código interno y serial únicos (CA2).",
        tags=TAGS,
    ),
)
class TabletManageListView(ManageLoansMixin, ListCreateAPIView):
    serializer_class = TabletSerializer

    def get_queryset(self):
        tablets = Tablet.objects.order_by("internal_code")
        wanted = self.request.query_params.get("status")
        if wanted:
            if wanted not in OperationalStatus.values:
                raise ValidationError({"status": ["Estado operativo no válido."]})
            tablets = tablets.filter(operational_status=wanted)
        if search := self.request.query_params.get("search", "").strip():
            tablets = tablets.filter(
                Q(internal_code__icontains=search) | Q(serial__icontains=search)
            )
        return tablets


@extend_schema_view(
    get=extend_schema(summary="Detalle de tablet", tags=TAGS),
    put=extend_schema(summary="Editar tablet", tags=TAGS),
    patch=extend_schema(
        summary="Editar tablet o cambiar su estado",
        description=(
            "Envía `operational_status` para cambiar el estado: solo las OPERATIONAL se "
            "ofrecen para préstamo (CA3)."
        ),
        tags=TAGS,
    ),
)
class TabletManageDetailView(ManageLoansMixin, RetrieveUpdateAPIView):
    serializer_class = TabletSerializer
    queryset = Tablet.objects.all()


# --- Request (HU-22) ---------------------------------------------------------------------


class AvailabilityView(APIView):
    @extend_schema(
        summary="Horas de inicio disponibles de un día",
        description=(
            "Horas de inicio cada 30 minutos, dentro del horario de la Biblioteca, para un "
            "préstamo de `hours` horas (por defecto 3), con cuántas tablets quedan libres. "
            "Sin `date` se usa hoy. Vacío si la Biblioteca no presta ese día."
        ),
        parameters=[TabletAvailabilityQuerySerializer],
        responses=TabletAvailabilityResponseSerializer,
        tags=TAGS,
    )
    def get(self, request):
        query = TabletAvailabilityQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        day = query.validated_data.get("date") or timezone.localdate()
        blocks = selectors.day_availability(day, query.validated_data.get("hours"))
        return Response(
            {
                "date": day,
                "total": selectors.operational_count(),
                "slots": blocks,
                "message": None if blocks else CLOSED_DAY_MESSAGE,
            }
        )


def _my_loans(user):
    return TabletLoan.objects.filter(service_request__requester=user).select_related(
        "tablet", "service_request"
    )


@extend_schema_view(
    get=extend_schema(summary="Mis préstamos de tablet", tags=TAGS),
    post=extend_schema(
        summary="Solicitar préstamo de tablet",
        description=(
            "Sin `accept_terms: true` responde 400 y no registra nada (CA3). Si hay una tablet "
            "libre en ese horario queda apartada de una vez (decisión 8); la tablet concreta se "
            "asigna al entregarla. Dura `hours` horas (por defecto 3, máximo 4), dentro del "
            "horario de la Biblioteca, y se aparta con hasta `tablet-max-days-ahead` días (7) "
            "de anticipación. Si no quedan tablets responde 409 con las próximas horas libres "
            "(CA2). Los datos del solicitante que no se envíen se toman del perfil."
        ),
        request=LoanRequestSerializer,
        responses={201: LoanSerializer, 409: NoTabletSerializer},
        tags=TAGS,
    ),
)
class LoanListView(ListAPIView):
    serializer_class = LoanSerializer

    def get_queryset(self):
        return _my_loans(self.request.user)

    def post(self, request):
        data = LoanRequestSerializer(data=request.data, context={"request": request})
        data.is_valid(raise_exception=True)
        loan = services.request_loan(
            request.user,
            data.validated_data["date"],
            data.validated_data["start_time"],
            data.validated_data.get("hours"),
            requester_data={
                field: data.validated_data[field]
                for field in REQUESTER_FIELDS
                if field in data.validated_data
            },
        )
        return Response(LoanSerializer(loan).data, status=status.HTTP_201_CREATED)


class LoanCancelView(APIView):
    @extend_schema(
        summary="Cancelar mi préstamo de tablet",
        description=(
            "Solo un préstamo reservado (aún no entregado) y antes de que empiece su franja; "
            "si no, 400. El motivo es opcional. La tablet vuelve a quedar libre, queda en el "
            "historial y se notifica por correo. Un préstamo de otra persona responde 404."
        ),
        request=CancelLoanSerializer,
        responses=LoanSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        loan = get_object_or_404(_my_loans(request.user), pk=pk)
        data = CancelLoanSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.cancel_loan(loan, request.user, data.validated_data["reason"], by_requester=True)
        return Response(LoanSerializer(_my_loans(request.user).get(pk=pk)).data)


# --- Delivery and return (HU-23) ---------------------------------------------------------


def _with_records(loans):
    return loans.select_related(
        "tablet",
        "service_request__requester",
        "delivery__responsible",
        "return_record__responsible",
    ).prefetch_related(Prefetch("incidents", LoanIncident.objects.select_related("reported_by")))


def _staff_loans():
    return _with_records(TabletLoan.objects.all())


class StaffLoanListView(ManageLoansMixin, ListAPIView):
    serializer_class = StaffLoanSerializer

    @extend_schema(
        summary="Buscar préstamos",
        description=(
            "Por código de tablet, usuario (correo, nombres o identificación), texto libre "
            "(`search`: también el radicado TB-12), fecha, uno o varios estados "
            "(`status=PENDING,APPROVED`) o si tienen novedades (`has_incident=true`)."
        ),
        parameters=[StaffLoanQuerySerializer],
        tags=TAGS,
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        query = StaffLoanQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return _with_records(selectors.loan_search(query.validated_data))


class StaffLoanDetailView(ManageLoansMixin, APIView):
    @extend_schema(summary="Detalle de préstamo", responses=StaffLoanSerializer, tags=TAGS)
    def get(self, request, pk):
        return Response(StaffLoanSerializer(get_object_or_404(_staff_loans(), pk=pk)).data)


class DeliverView(ManageLoansMixin, APIView):
    @extend_schema(
        summary="Registrar entrega",
        description=(
            "Solo préstamos reservados. `tablet` es el código interno de la tablet que se "
            "entrega (se escanea del código de barras); debe estar operativa y no prestada. "
            "Guarda fecha y hora, estado y accesorios, y el préstamo pasa a En curso (CA1). "
            "`format_condition` es el estado del formato (con OTHER, `observations` es "
            "obligatorio) y `signature` la firma en pantalla del usuario (null si firmó en "
            "papel): un trazo inválido responde 400 «La firma no es válida: vuelve a firmar.»"
        ),
        request=DeliverSerializer,
        responses=StaffLoanSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        loan = get_object_or_404(_staff_loans(), pk=pk)
        data = DeliverSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.deliver_loan(
            loan,
            request.user,
            tablet=data.validated_data["tablet"],
            condition=data.validated_data["device_condition"],
            accessories=data.validated_data.get("accessories", ""),
            observations=data.validated_data.get("observations", ""),
            format_condition=data.validated_data.get("format_condition", ""),
            signature=data.validated_data.get("signature"),
        )
        return Response(StaffLoanSerializer(_staff_loans().get(pk=pk)).data)


class ReturnView(ManageLoansMixin, APIView):
    @extend_schema(
        summary="Registrar devolución",
        description=(
            "Cierra el préstamo y la tablet vuelve a estar disponible (CA2). Un equipo dañado "
            "(con `damage_description`) o `missing_accessories` crean novedades y la tablet "
            "dañada sale del préstamo (CA3). Una devolución tardía guarda los minutos de "
            "retraso y una novedad de devolución tardía (CA4). Guarda `receipt_code`, el "
            "SHA-256 de los datos de la constancia, para comprobar un PDF desde el servidor."
        ),
        request=ReturnSerializer,
        responses=StaffLoanSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        loan = get_object_or_404(_staff_loans(), pk=pk)
        data = ReturnSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.return_loan(
            loan,
            request.user,
            condition=data.validated_data["device_condition"],
            accessories=data.validated_data.get("accessories", ""),
            observations=data.validated_data.get("observations", ""),
            damage_description=data.validated_data.get("damage_description", ""),
            missing_accessories=data.validated_data.get("missing_accessories", ""),
        )
        return Response(StaffLoanSerializer(_staff_loans().get(pk=pk)).data)


class StaffLoanCancelView(ManageLoansMixin, APIView):
    @extend_schema(
        summary="Cancelar préstamo (personal)",
        description=(
            "Solo un préstamo reservado (aún no entregado), en cualquier momento: sirve "
            "también para cerrar los que nadie recogió. Motivo obligatorio. La tablet queda "
            "libre, queda en el historial y se notifica al usuario. Otro estado: 400. "
            "`reason_category` (opcional por ahora) es la categoría para las estadísticas."
        ),
        request=StaffCancelLoanSerializer,
        responses=StaffLoanSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        loan = get_object_or_404(_staff_loans(), pk=pk)
        data = StaffCancelLoanSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.cancel_loan(loan, request.user, **data.validated_data, by_requester=False)
        return Response(StaffLoanSerializer(_staff_loans().get(pk=pk)).data)


# --- Incidents (HU-24) -------------------------------------------------------------------


class IncidentListView(ManageLoansMixin, ListAPIView):
    serializer_class = IncidentSerializer

    @extend_schema(
        summary="Novedades de préstamos",
        parameters=[
            OpenApiParameter("type", OpenApiTypes.STR, enum=IncidentType.values),
            OpenApiParameter("from", OpenApiTypes.DATE),
            OpenApiParameter("to", OpenApiTypes.DATE),
        ],
        tags=TAGS,
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        query = IncidentQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return selectors.incidents(query.validated_data)
