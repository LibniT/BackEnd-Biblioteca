import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.advisories.models import (
    AdvisoryAppointment,
    AdvisorySchedule,
    AdvisoryScheduleDay,
    AdvisorySlot,
    AdvisoryTopic,
)
from apps.core.models import (
    DayOfWeek,
    Modality,
    RequestStatus,
    RequestType,
    Role,
    ServiceRequest,
    User,
    UserRole,
    UserType,
)

TODAY = timezone.localdate()
# A Monday at least a week ahead, so every slot of the tests is in the future.
NEXT_MONDAY = TODAY + datetime.timedelta(days=7 - TODAY.weekday() + 7)


def make_user(email, institutional_id, **extra):
    return User.objects.create_user(
        email=email,
        institutional_id=institutional_id,
        first_name=extra.pop("first_name", "Ana"),
        last_name=extra.pop("last_name", "Pérez"),
        user_type=extra.pop("user_type", UserType.STUDENT),
        **extra,
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def facilitator():
    user = make_user(
        "facilitador@unicesar.edu.co", "9001", first_name="Luis", user_type=UserType.TEACHER
    )
    UserRole.objects.create(user=user, role=Role.objects.get(code="facilitador"))
    return user


@pytest.fixture
def student():
    return make_user("estudiante@unicesar.edu.co", "9002", program="Ingeniería de Sistemas")


@pytest.fixture
def admin_user():
    user = make_user("admin@unicesar.edu.co", "9003", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=Role.objects.get(code="administrador"))
    return user


@pytest.fixture
def topic():
    return AdvisoryTopic.objects.create(name="Normas APA", description="Citas y referencias")


def make_schedule(topic, facilitator, days=(DayOfWeek.MONDAY,), **fields):
    values = {
        "start_date": NEXT_MONDAY,
        "end_date": NEXT_MONDAY + datetime.timedelta(days=13),
        "start_time": datetime.time(8, 0),
        "end_time": datetime.time(10, 0),
        "slot_duration": 60,
        "capacity": 1,
        "modality": Modality.IN_PERSON,
        **fields,
    }
    schedule = AdvisorySchedule.objects.create(topic=topic, facilitator=facilitator, **values)
    for day in days:
        AdvisoryScheduleDay.objects.create(schedule=schedule, day_of_week=day)
    return schedule


def make_appointment(slot, user, status=RequestStatus.APPROVED):
    """An appointment written directly, for slots book_slot() would refuse (past)."""
    service_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.ADVISORY, status=status
    )
    return AdvisoryAppointment.objects.create(
        service_request=service_request, slot=slot, need_description="Revisar mi tesis"
    )


def make_slot(schedule, date, start, end, capacity=1):
    return AdvisorySlot.objects.create(
        schedule=schedule, date=date, start_time=start, end_time=end, capacity=capacity
    )
