"""Training requests (RF-10 / HU-10)."""

from django.db import transaction

from apps.core.models import (
    RequestStatus,
    RequestType,
    ServiceRequest,
    ServiceRequestHistory,
    User,
)
from apps.notifications.models import EventType
from apps.notifications.services import queue_notification

from .models import TrainingRequest

CREATED_SUBJECT = "Recibimos tu solicitud de capacitación"
CREATED_BODY = (
    "Hola {first_name},\n\n"
    "Registramos tu solicitud de capacitación en «{training_line}» para el "
    "{desired_date} a las {desired_time}. Su estado es Pendiente: te avisaremos "
    "cuando el personal de la Biblioteca la revise.\n\n"
    "Biblioteca Universidad Popular del Cesar"
)


@transaction.atomic
def create_training_request(*, requester: User, data: dict) -> TrainingRequest:
    """Register the request as PENDING and notify the requester (HU-10, CA1)."""
    service_request = ServiceRequest.objects.create(
        requester=requester,
        request_type=RequestType.TRAINING,
        status=RequestStatus.PENDING,
    )
    ServiceRequestHistory.objects.create(
        request=service_request,
        previous_status="",
        new_status=RequestStatus.PENDING,
        changed_by=requester,
        reason="Solicitud creada por el usuario.",
    )
    training = TrainingRequest.objects.create(service_request=service_request, **data)
    queue_notification(
        user=requester,
        event_type=EventType.REQUEST_CREATED,
        service_request=service_request,
        context={
            "first_name": requester.first_name,
            "training_line": training.training_line.name,
            "desired_date": training.desired_date.strftime("%d/%m/%Y"),
            "desired_time": training.desired_time.strftime("%H:%M"),
            "request_id": service_request.pk,
        },
        default_subject=CREATED_SUBJECT,
        default_body=CREATED_BODY,
    )
    return training
