"""Read queries of trainings."""

from apps.core.models import RequestStatus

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
