"""Read queries of trainings."""

from django.db.models import Prefetch, Q, QuerySet

from apps.core.models import RequestStatus, ServiceRequestHistory, User

from .models import TrainingLine, TrainingRequest

# Requests still waiting for or holding a training (HU-09, CA3).
ACTIVE_STATUSES = (
    RequestStatus.PENDING,
    RequestStatus.RESCHEDULE_PROPOSED,
    RequestStatus.APPROVED,
)


def active_requests_count(line: TrainingLine) -> int:
    return TrainingRequest.objects.filter(
        training_line=line, service_request__status__in=ACTIVE_STATUSES
    ).count()


def _with_people() -> QuerySet[TrainingRequest]:
    return TrainingRequest.objects.select_related(
        "service_request__requester", "training_line", "responsible"
    )


def training_inbox(filters: dict) -> QuerySet[TrainingRequest]:
    """Staff inbox (HU-12), newest first. `from` and `to` include both days."""
    trainings = _with_people()
    if filters.get("status"):
        trainings = trainings.filter(service_request__status=filters["status"])
    if filters.get("line"):
        trainings = trainings.filter(training_line_id=filters["line"])
    if filters.get("responsible"):
        trainings = trainings.filter(responsible_id=filters["responsible"])
    if filters.get("from"):
        trainings = trainings.filter(desired_date__gte=filters["from"])
    if filters.get("to"):
        trainings = trainings.filter(desired_date__lte=filters["to"])
    return trainings.order_by("-service_request__created_at", "-pk")


def training_with_history(queryset: QuerySet[TrainingRequest], service_request_id: int):
    """One training of `queryset`, by its request id, with the history; None if absent."""
    return (
        queryset.select_related("service_request__requester", "training_line", "responsible")
        .prefetch_related(
            Prefetch(
                "service_request__history",
                ServiceRequestHistory.objects.select_related("changed_by"),
            )
        )
        .filter(service_request_id=service_request_id)
        .first()
    )


def eligible_responsibles(permission_code: str) -> QuerySet[User]:
    """Active users who can be a training's responsible (HU-12, CA3).

    Same rule as services._check_responsible(): user.has_perm(code), that is, an active
    role that grants it, or an active superuser.
    """
    granted = Q(
        user_roles__role__is_active=True,
        user_roles__role__role_permissions__permission__code=permission_code,
    )
    return (
        User.objects.filter(granted | Q(is_superuser=True), is_active=True)
        .distinct()
        .order_by("last_name", "first_name", "pk")
    )
