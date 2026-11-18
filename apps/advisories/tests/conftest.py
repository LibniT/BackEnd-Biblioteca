import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.advisories.models import AdvisoryAppointment, AdvisoryTopic
from apps.core.models import (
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
# A Monday at least a week ahead: beyond the 3-day notice and the 24 h cancellation limit.
NEXT_MONDAY = TODAY + datetime.timedelta(days=7 - TODAY.weekday() + 7)
TEN, ELEVEN = datetime.time(10), datetime.time(11)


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
    return make_user(
        "estudiante@unicesar.edu.co", "9002", program="Ingeniería de Sistemas", semester="5"
    )


@pytest.fixture
def admin_user():
    user = make_user(
        "admin@unicesar.edu.co", "9003", first_name="María", user_type=UserType.ADMINISTRATIVE
    )
    UserRole.objects.create(user=user, role=Role.objects.get(code="administrador"))
    return user


@pytest.fixture
def topic():
    return AdvisoryTopic.objects.create(name="Normas APA", description="Citas y referencias")


def make_appointment(
    user,
    topic,
    status=RequestStatus.PENDING,
    *,
    day=NEXT_MONDAY,
    start=TEN,
    end=ELEVEN,
    facilitator=None,
    **fields,
):
    """An appointment written directly, in any status. Approved and later ones get the
    date assigned (the same as the desired one)."""
    service_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.ADVISORY, status=status
    )
    scheduled = status not in (RequestStatus.PENDING, RequestStatus.REJECTED)
    values = {
        "modality": Modality.IN_PERSON,
        "need_description": "Revisar mi tesis",
        "desired_date": day,
        "desired_time": start,
        **(
            {
                "scheduled_date": day,
                "start_time": start,
                "end_time": end,
                "facilitator": facilitator,
            }
            if scheduled
            else {}
        ),
        **fields,
    }
    return AdvisoryAppointment.objects.create(
        service_request=service_request, topic=topic, **values
    )
