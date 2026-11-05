"""Texts of the automatic e-mails (RF-28 / HU-28).

They are part of the general parameters, so they use the same permission:
`system_config.manage_parameters`. Sending the e-mails is HU-27.
"""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import RequestType
from apps.core.permissions import HasPermissionCode
from apps.system_config.views import MANAGE_PARAMETERS

from .models import EventType, Notification, NotificationTemplate
from .serializers import (
    MyNotificationQuerySerializer,
    MyNotificationSerializer,
    NotificationTemplateSerializer,
)

TAGS = ["notifications"]
PLACEHOLDERS_NOTE = (
    " El asunto y el cuerpo pueden usar variables entre llaves, p. ej. `{first_name}`; cada "
    "servicio indica cuáles envía (capacitaciones: `first_name`, `training_line`, "
    "`desired_date`, `desired_time`, `request_id`). Una variable que el servicio no envía "
    "se deja tal cual en el correo."
)


class ManageTemplatesMixin:
    permission_classes = [HasPermissionCode]
    required_permission = MANAGE_PARAMETERS


@extend_schema_view(
    get=extend_schema(
        summary="Plantillas de correo automático (administración)",
        description=(
            "Textos de las comunicaciones automáticas, por evento y servicio. `search` busca "
            "en nombre, asunto, cuerpo y en el nombre del evento o del servicio."
        ),
        parameters=[OpenApiParameter("search", str, description="Texto a buscar.")],
        tags=TAGS,
    ),
    post=extend_schema(
        summary="Crear plantilla de correo automático (administración)",
        description=(
            "Sin `request_type` la plantilla aplica a todos los servicios; una plantilla de un "
            "servicio específico tiene prioridad sobre la general. Solo puede haber una por "
            "evento y tipo de solicitud." + PLACEHOLDERS_NOTE
        ),
        tags=TAGS,
    ),
)
class NotificationTemplateListView(ManageTemplatesMixin, ListCreateAPIView):
    serializer_class = NotificationTemplateSerializer

    def get_queryset(self):
        templates = NotificationTemplate.objects.order_by("event_type", "request_type", "pk")
        term = self.request.query_params.get("search", "").strip()
        if not term:
            return templates
        # Event and service are choices: match their Spanish label, as the portal shows it.
        lowered = term.lower()
        events = [value for value, label in EventType.choices if lowered in label.lower()]
        services = [value for value, label in RequestType.choices if lowered in label.lower()]
        return templates.filter(
            Q(name__icontains=term)
            | Q(subject__icontains=term)
            | Q(body__icontains=term)
            | Q(event_type__in=events)
            | Q(request_type__in=services)
        )


@extend_schema_view(
    get=extend_schema(summary="Detalle de una plantilla de correo (administración)", tags=TAGS),
    put=extend_schema(
        summary="Editar plantilla de correo (administración)",
        description=PLACEHOLDERS_NOTE.strip(),
        tags=TAGS,
    ),
    patch=extend_schema(
        summary="Editar parcialmente una plantilla de correo (administración)",
        description="Envía `is_active: false` para volver al texto por defecto del servicio.",
        tags=TAGS,
    ),
    delete=extend_schema(
        summary="Eliminar plantilla de correo (administración)",
        description="El servicio vuelve a usar su texto por defecto.",
        tags=TAGS,
    ),
)
class NotificationTemplateDetailView(ManageTemplatesMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = NotificationTemplateSerializer
    queryset = NotificationTemplate.objects.all()


# --- The user's bell ---------------------------------------------------------------------
# Every path works on request.user's notifications only: someone else's id answers 404.


def _my_notifications(user):
    return (
        Notification.objects.filter(user=user)
        .select_related("service_request")
        .order_by("-created_at", "-pk")
    )


@extend_schema(
    summary="Mis notificaciones (campana)",
    description=(
        "Los avisos que el sistema le envió al usuario (solicitud creada, aprobada, "
        "cancelada, recordatorios, préstamos vencidos…), el más reciente primero. Paginado; "
        "`unread_count` trae cuántas siguen sin leer. `?unread=true` lista solo esas. "
        "`status` dice qué pasó con el correo: PENDING, SENT, FAILED o NOT_SENT (el evento "
        "no tenía plantilla activa: hay aviso en la campana pero no se envió correo). "
        "`request_type` dice a qué servicio pertenece la solicitud."
    ),
    parameters=[MyNotificationQuerySerializer],
    tags=TAGS,
)
class MyNotificationListView(ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = MyNotificationSerializer

    def get_queryset(self):
        query = MyNotificationQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        notifications = _my_notifications(self.request.user)
        if query.validated_data["unread"]:
            notifications = notifications.filter(read_at=None)
        return notifications

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        response.data["unread_count"] = _my_notifications(request.user).filter(read_at=None).count()
        return response


class MyNotificationReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Marcar una notificación como leída",
        description="Si ya estaba leída, conserva la fecha original. Ajena o inexistente: 404.",
        request=None,
        responses=MyNotificationSerializer,
        tags=TAGS,
    )
    def post(self, request, pk):
        notification = get_object_or_404(_my_notifications(request.user), pk=pk)
        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at", "updated_at"])
        return Response(MyNotificationSerializer(notification).data)


class MyNotificationReadAllView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Marcar todas mis notificaciones como leídas",
        request=None,
        responses=inline_serializer(
            name="ReadAllResult", fields={"updated": serializers.IntegerField()}
        ),
        tags=TAGS,
    )
    def post(self, request):
        updated = (
            _my_notifications(request.user)
            .filter(read_at=None)
            .update(read_at=timezone.now(), updated_at=timezone.now())
        )
        return Response({"updated": updated})
