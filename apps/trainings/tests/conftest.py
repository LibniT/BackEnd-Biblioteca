import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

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
from apps.system_config.business_days import next_business_day
from apps.trainings.models import TrainingLine, TrainingRequest

# A business day at least a week ahead (no holidays exist in the test database).
NEXT_WEEK = timezone.localdate() + datetime.timedelta(days=7)
TEN = datetime.time(10, 0)


def a_business_day() -> datetime.date:
    return next_business_day(NEXT_WEEK)


def make_user(email, *, role=None, **extra):
    user = User.objects.create_user(
        email=email,
        institutional_id=email.split("@")[0],
        first_name=extra.pop("first_name", "Ana"),
        last_name=extra.pop("last_name", "Pérez"),
        user_type=extra.pop("user_type", UserType.STUDENT),
        **extra,
    )
    if role:
        UserRole.objects.create(user=user, role=Role.objects.get(name=role))
    return user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_line(name="Bases de datos académicas", **fields):
    return TrainingLine.objects.get_or_create(name=name, defaults=fields)[0]


def make_training(user, status=RequestStatus.PENDING, line=None, **fields):
    """A training request written directly, in any status."""
    service_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.TRAINING, status=status
    )
    values = {
        "training_line": line or make_line(),
        "modality": Modality.IN_PERSON,
        "desired_date": a_business_day(),
        "desired_time": TEN,
        "objective": "Aprender a buscar en Scopus",
        "group_or_subject": "Ingeniería 5A",
        "estimated_participants": 25,
        **fields,
    }
    return TrainingRequest.objects.create(service_request=service_request, **values)


@pytest.fixture
def requester():
    return make_user("estudiante@unicesar.edu.co", program="Ingeniería de Sistemas")


@pytest.fixture
def staff():
    return make_user(
        "formacion@unicesar.edu.co",
        role="Personal autorizado",
        first_name="Marta",
        user_type=UserType.ADMINISTRATIVE,
    )


@pytest.fixture
def admin_user():
    return make_user(
        "admin@unicesar.edu.co", role="Administrador", user_type=UserType.ADMINISTRATIVE
    )
