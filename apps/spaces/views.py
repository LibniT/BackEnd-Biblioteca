"""Space catalog (RF-16 / HU-16) and its public listing (HU-17).

Everything under manage/ requires `spaces.manage_spaces`; the public listing only
shows active spaces with their active opening hours.
"""

from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework.exceptions import ValidationError
from rest_framework.generics import (
    ListCreateAPIView,
    RetrieveAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasPermissionCode

from . import selectors
from .models import Space, SpaceSchedule, SpaceStatus
from .serializers import (
    PublicSpaceListResponseSerializer,
    PublicSpaceSerializer,
    SpaceScheduleSerializer,
    SpaceStatusSerializer,
    SpaceWriteSerializer,
)

# Permission code. It lives in core_permission; the migration that seeds it is pending
# (see the PR): until then only superusers pass.
MANAGE_SPACES = "spaces.manage_spaces"

TAGS = ["spaces"]
NO_SPACES_MESSAGE = "En este momento no hay espacios disponibles para reservar."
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
            "y no admite reservas nuevas."
        ),
        request=SpaceStatusSerializer,
        responses=SpaceWriteSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        space = get_object_or_404(Space, pk=pk)
        serializer = SpaceStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        space.status = serializer.validated_data["status"]
        space.save(update_fields=["status", "updated_at"])
        space = selectors.all_spaces().get(pk=space.pk)
        return Response(SpaceWriteSerializer(space, context={"request": request}).data)


# --- Opening hours (HU-16) -------------------------------------------------------------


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
