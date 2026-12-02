"""Shared write operations on service requests (RF-08).

Every module opens, moves and annotates its requests through these three functions,
so the history row and the usage record (HU-25) are never forgotten. The caller holds
the transaction and, for an existing request, the row lock (select_for_update).
"""

import logging
from collections import Counter
from collections.abc import Callable, Iterable

from django.utils import timezone

from apps.statistics.services import record_usage, update_usage_status
from apps.system_config.models import GeneralParameter

from .models import ServiceRequest, ServiceRequestHistory, User

logger = logging.getLogger(__name__)

# --- Personal data policy (Ley 1581 de 2012) ---------------------------------------------

# General parameter with the version of the policy users accept (system_config.0004).
PRIVACY_VERSION_PARAMETER = "privacy-policy-version"
DEFAULT_PRIVACY_VERSION = "Acuerdo 019 de 2020"


def privacy_policy_version() -> str:
    """The version in force. Changing the parameter asks every user to accept again."""
    value = (
        GeneralParameter.objects.filter(code=PRIVACY_VERSION_PARAMETER)
        .values_list("value", flat=True)
        .first()
    )
    return (value or "").strip() or DEFAULT_PRIVACY_VERSION


def accept_privacy_policy(user: User) -> User:
    """Record that `user` accepted the version in force, and when."""
    user.privacy_accepted_at = timezone.now()
    user.privacy_version = privacy_policy_version()
    user.save(update_fields=["privacy_accepted_at", "privacy_version", "updated_at"])
    return user


def open_request(
    *, requester, request_type: str, status: str, actor, reason: str, created_by=None
) -> ServiceRequest:
    """Create the request with its first history row and queue its usage record.

    The record is written after the commit, so the module's detail row created right
    after this call is already there. `created_by` is the staff member who registers
    it on behalf of `requester` (RF-19).
    """
    service_request = ServiceRequest.objects.create(
        requester=requester, created_by=created_by, request_type=request_type, status=status
    )
    ServiceRequestHistory.objects.create(
        request=service_request,
        previous_status="",
        new_status=status,
        changed_by=actor,
        reason=reason,
    )
    record_usage(service_request)
    return service_request


def change_status(
    service_request: ServiceRequest,
    actor,
    new_status: str,
    reason: str = "",
    *,
    close=False,
    reason_category: str = "",
) -> None:
    """Set the request's status, leave a history row with who did it and why, and
    refresh its usage record. `close` stamps closed_at, for final states.
    `actor` None means the system did it. `reason_category` is the closed reason of a
    rejection or cancellation (ReasonCategory), for the statistics.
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
        reason_category=reason_category,
    )
    update_usage_status(service_request)


def note_change(service_request: ServiceRequest, actor, reason: str) -> None:
    """A change that keeps the status (a modified reservation, a corrected record):
    a history row with previous = new status, and the usage record refreshed."""
    service_request.save(update_fields=["updated_at"])
    ServiceRequestHistory.objects.create(
        request=service_request,
        previous_status=service_request.status,
        new_status=service_request.status,
        changed_by=actor,
        reason=reason,
    )
    update_usage_status(service_request)


def close_each(items: Iterable, close_one: Callable) -> tuple[Counter, int]:
    """Run `close_one(item)` for each item of a periodic closing job.

    `close_one` runs in its own transaction, re-reads the status under lock and returns
    the new status, or None when someone changed the item meanwhile. A failure is logged
    and the others go on. Returns (how many reached each status, failures).
    """
    closed, failed = Counter(), 0
    for item in items:
        try:
            new_status = close_one(item)
        except Exception:
            logger.exception("Could not close %s %s", type(item).__name__, item.pk)
            failed += 1
            continue
        if new_status:
            closed[new_status] += 1
    return closed, failed
