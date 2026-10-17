"""Conflict detection for space reservations (RF-18 / HU-18)."""

from apps.core.models import RequestStatus
from apps.spaces.models import SpaceBlock, SpaceReservation


def find_conflicts(space, start_dt, end_dt, exclude_id=None):
    """Detect overlap conflicts for a proposed reservation.

    Checks active reservations through ServiceRequest status (no local status
    field) and institutional blockages (SpaceBlock).
    """
    conflicts = {
        "conflict": False,
        "reservations": [],
        "blocks": [],
    }

    # --- Active reservations (via ServiceRequest status) ---
    # They must share the same calendar day and overlap in time.
    target_date = start_dt.date()
    # Overlap for same-day intervals:
    # existing.start < target_end AND existing.end > target_start
    reservation_qs = SpaceReservation.objects.filter(
        space=space,
        date=target_date,
        start_time__lt=end_dt.time(),
        end_time__gt=start_dt.time(),
        service_request__status__in=[
            RequestStatus.PENDING,
            RequestStatus.APPROVED,
            RequestStatus.IN_PROGRESS,
        ],
    )
    if exclude_id is not None:
        reservation_qs = reservation_qs.exclude(id=exclude_id)

    conflicts["reservations"] = list(reservation_qs)

    # --- Institutional blockages (date + optional time overlap) ---
    # Block applies when its date range covers the target date
    # and, if it has times, those overlap with the target interval.
    block_qs = SpaceBlock.objects.filter(
        space=space,
        start_date__lte=target_date,
        end_date__gte=target_date,
    )
    # For blocks with explicit times, enforce interval overlap.
    # We split the check for code clarity; blocks covering full days
    # always conflict when they overlap the target day.
    overlapping_blocks = []
    for block in block_qs:
        if block.start_time is not None and block.end_time is not None:
            # Block has explicit hours; overlap requires time intersection.
            if (
                block.start_time < end_dt.time()
                and block.end_time > start_dt.time()
            ):
                overlapping_blocks.append(block)
        else:
            # Full-day block; conflicts with any interval on that day.
            overlapping_blocks.append(block)

    conflicts["blocks"] = overlapping_blocks

    conflicts["conflict"] = bool(
        conflicts["reservations"] or conflicts["blocks"]
    )
    return conflicts
