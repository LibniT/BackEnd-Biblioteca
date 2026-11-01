"""Unit tests for spaces service conflict detection (RF-18 / HU-18)."""

from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from apps.core.models import (
    RequestStatus,
    RequestType,
    ServiceRequest,
    User,
)
from apps.spaces.models import Space, SpaceBlock, SpaceReservation, SpaceSchedule
from apps.spaces.services import find_conflicts, validate_reservation
from apps.system_config.business_days import next_business_day


@pytest.fixture
def user():
    return User.objects.create_user(
        email="testuser@uni.edu.co",
        institutional_id="2023001",
        first_name="Test",
        last_name="User",
    )


@pytest.fixture
def space():
    space = Space.objects.create(name="Test Space", capacity=10)
    for day in range(7):
        SpaceSchedule.objects.create(
            space=space, day_of_week=day, start_time="08:00", end_time="20:00"
        )
    return space


@pytest.fixture
def next_week():
    # A week ahead on a weekend is not a business day, so move to the next one.
    return next_business_day(timezone.localdate() + timedelta(days=7))


@pytest.fixture
def active_service_request(user):
    return ServiceRequest.objects.create(
        requester=user,
        request_type=RequestType.SPACE_RESERVATION,
        status=RequestStatus.APPROVED,
    )


@pytest.fixture
def pending_service_request(user):
    return ServiceRequest.objects.create(
        requester=user,
        request_type=RequestType.SPACE_RESERVATION,
        status=RequestStatus.PENDING,
    )


@pytest.mark.django_db
def test_find_conflicts_two_reservations_overlap(space, active_service_request):
    """Scenario 1: Two reservations overlap in time (same date, overlapping intervals)."""
    SpaceReservation.objects.create(
        service_request=active_service_request,
        space=space,
        date=timezone.now().date(),
        start_time="09:00",
        end_time="11:00",
        purpose="Reunión",
        estimated_attendees=5,
    )

    start_dt = datetime.combine(timezone.now().date(), datetime.strptime("10:30", "%H:%M").time())
    end_dt = datetime.combine(timezone.now().date(), datetime.strptime("12:00", "%H:%M").time())

    result = find_conflicts(space, start_dt, end_dt)
    assert result["conflict"] is True
    assert len(result["reservations"]) == 1
    assert len(result["blocks"]) == 0


@pytest.mark.django_db
def test_find_conflicts_two_reservations_no_overlap(space, active_service_request):
    """Scenario 2: Two reservations do NOT overlap in time."""
    SpaceReservation.objects.create(
        service_request=active_service_request,
        space=space,
        date=timezone.now().date(),
        start_time="09:00",
        end_time="11:00",
        purpose="Clase",
        estimated_attendees=3,
    )

    start_dt = datetime.combine(timezone.now().date(), datetime.strptime("12:00", "%H:%M").time())
    end_dt = datetime.combine(timezone.now().date(), datetime.strptime("14:00", "%H:%M").time())

    result = find_conflicts(space, start_dt, end_dt)
    assert result["conflict"] is False
    assert len(result["reservations"]) == 0
    assert len(result["blocks"]) == 0


@pytest.mark.django_db
def test_find_conflicts_full_day_block(space):
    """Scenario 3: A full-day institutional block conflicts."""
    today = timezone.now().date()
    SpaceBlock.objects.create(
        space=space,
        start_date=today,
        end_date=today,
        reason="Mantenimiento completo",
    )

    start_dt = datetime.combine(today, datetime.strptime("10:00", "%H:%M").time())
    end_dt = datetime.combine(today, datetime.strptime("12:00", "%H:%M").time())

    result = find_conflicts(space, start_dt, end_dt)
    assert result["conflict"] is True
    assert len(result["reservations"]) == 0
    assert len(result["blocks"]) == 1


@pytest.mark.django_db
def test_find_conflicts_hour_block(space):
    """Scenario 4: An institutional block by hours conflicts."""
    today = timezone.now().date()
    SpaceBlock.objects.create(
        space=space,
        start_date=today,
        end_date=today,
        start_time="10:30",
        end_time="14:00",
        reason="Evento institucional parcial",
    )

    start_dt = datetime.combine(today, datetime.strptime("13:00", "%H:%M").time())
    end_dt = datetime.combine(today, datetime.strptime("15:00", "%H:%M").time())

    result = find_conflicts(space, start_dt, end_dt)
    assert result["conflict"] is True
    assert len(result["reservations"]) == 0
    assert len(result["blocks"]) == 1


@pytest.mark.django_db
def test_find_conflicts_exclude_id(space, active_service_request):
    """Scenario 5: The exclude_id parameter excludes the given reservation."""
    reservation = SpaceReservation.objects.create(
        service_request=active_service_request,
        space=space,
        date=timezone.now().date(),
        start_time="09:00",
        end_time="11:00",
        purpose="Reunión excluida",
        estimated_attendees=5,
    )

    start_dt = datetime.combine(timezone.now().date(), datetime.strptime("10:00", "%H:%M").time())
    end_dt = datetime.combine(timezone.now().date(), datetime.strptime("12:00", "%H:%M").time())

    result = find_conflicts(space, start_dt, end_dt, exclude_id=reservation.id)
    assert result["conflict"] is False
    assert len(result["reservations"]) == 0


@pytest.mark.django_db
def test_validate_reservation_capacity_exceeded(space, next_week):
    """Scenario: Capacity exceeded - estimated_attendees > space.capacity."""
    result = validate_reservation(
        space=space,
        date=next_week,
        start_time=datetime.strptime("10:00", "%H:%M").time(),
        end_time=datetime.strptime("12:00", "%H:%M").time(),
        estimated_attendees=15,  # space.capacity is 10
    )
    assert result["valid"] is False
    assert result["error_code"] == "CAPACITY_EXCEEDED"
    assert "excede la capacidad máxima del espacio (10)" in result["message"]


@pytest.mark.django_db
def test_validate_reservation_schedule_conflict(space, active_service_request, next_week):
    """Scenario: Schedule conflict with existing reservation, returns alternatives."""
    # Create an existing reservation from 09:00 to 11:00
    SpaceReservation.objects.create(
        service_request=active_service_request,
        space=space,
        date=next_week,
        start_time="09:00",
        end_time="11:00",
        purpose="Reunión existente",
        estimated_attendees=5,
    )

    # Try to reserve overlapping time (10:00-12:00)
    result = validate_reservation(
        space=space,
        date=next_week,
        start_time=datetime.strptime("10:00", "%H:%M").time(),
        end_time=datetime.strptime("12:00", "%H:%M").time(),
        estimated_attendees=5,
    )
    assert result["valid"] is False
    assert result["error_code"] == "SCHEDULE_CONFLICT"
    assert "conflicts" in result  # conflicts data is included
    assert "alternative_slots" in result
    assert isinstance(result["alternative_slots"], list)
    # Should have up to 3 alternative slots
    assert len(result["alternative_slots"]) <= 3


@pytest.mark.django_db
def test_validate_reservation_success(space, next_week):
    """Scenario: Valid reservation - capacity ok and no conflicts."""
    result = validate_reservation(
        space=space,
        date=next_week,
        start_time=datetime.strptime("10:00", "%H:%M").time(),
        end_time=datetime.strptime("12:00", "%H:%M").time(),
        estimated_attendees=5,  # within capacity (10)
    )
    assert result["valid"] is True


@pytest.mark.django_db
def test_validate_reservation_ignores_the_excluded_reservation(
    space, pending_service_request, next_week
):
    """Approving or modifying re-validates the reservation itself: it must not block."""
    reservation = SpaceReservation.objects.create(
        service_request=pending_service_request,
        space=space,
        date=next_week,
        start_time="10:00",
        end_time="11:00",
        purpose="Pendiente",
        estimated_attendees=5,
    )
    result = validate_reservation(
        space=space,
        date=next_week,
        start_time=datetime.strptime("10:00", "%H:%M").time(),
        end_time=datetime.strptime("11:00", "%H:%M").time(),
        estimated_attendees=5,
        exclude_id=reservation.pk,
    )
    assert result["valid"] is True


@pytest.mark.django_db
def test_validate_reservation_rejects_an_hour_already_past_today(space):
    now = timezone.localtime()
    one_hour_ago = (now - timedelta(hours=1)).time()
    if one_hour_ago > now.time():
        pytest.skip("Right after midnight there is no earlier hour today.")
    result = validate_reservation(
        space=space,
        date=now.date(),
        start_time=one_hour_ago,
        end_time=now.time(),
        estimated_attendees=1,
    )
    assert result["error_code"] == "PAST_DATE"
