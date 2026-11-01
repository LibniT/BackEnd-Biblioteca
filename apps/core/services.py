"""Shared write operations on service requests (RF-08)."""

from django.utils import timezone

from .models import ServiceRequest, ServiceRequestHistory


def change_status(
    service_request: ServiceRequest, actor, new_status: str, reason: str = "", *, close=False
) -> None:
    """Set the request's status and leave a history row with who did it and why.

    `close` stamps closed_at, for final states. The caller holds the row lock
    (select_for_update) and the transaction.
    """
    previous = service_request.status
    service_request.status = new_status
    fields = ["status", "updated_at"]
    if close:
        service_request.closed_at = timezone.now()
        fields.append("closed_at")
    service_request.save(update_fields=fields)
    ServiceRequestHistory.objects.create(
        request=service_request,
        previous_status=previous,
        new_status=new_status,
        changed_by=actor,
        reason=reason,
    )
