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
from apps.notifications.services import notify

from .models import TrainingRequest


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
    notify(
        EventType.REQUEST_CREATED,
        requester,
        {
            "training_line": training.training_line.name,
            "desired_date": training.desired_date.strftime("%d/%m/%Y"),
            "desired_time": training.desired_time.strftime("%H:%M"),
        },
        service_request,
    )
    return training
