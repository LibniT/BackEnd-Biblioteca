"""Texts of the automatic e-mails (RF-28 / HU-28).

They are part of the general parameters, so they use the same permission:
`system_config.manage_parameters`. Sending the e-mails is HU-27.
"""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView

from apps.core.permissions import HasPermissionCode
from apps.system_config.views import MANAGE_PARAMETERS

from .models import NotificationTemplate
from .serializers import NotificationTemplateSerializer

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
        description="Textos de las comunicaciones automáticas, por evento y servicio.",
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
    queryset = NotificationTemplate.objects.order_by("event_type", "request_type", "pk")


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
