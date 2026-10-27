import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import (
    RequestStatus,
    RequestType,
    Role,
    ServiceRequest,
    User,
    UserRole,
    UserType,
)
from apps.tablets.models import Tablet, TabletLoan

TODAY = timezone.localdate()
# A Monday at least a week ahead: a business day whose loan blocks are all in the future.
NEXT_MONDAY = TODAY + datetime.timedelta(days=7 - TODAY.weekday() + 7)
EIGHT, TEN, NOON = datetime.time(8), datetime.time(10), datetime.time(12)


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
def student():
    return make_user("estudiante@unicesar.edu.co", "8001")


@pytest.fixture
def staff():
    user = make_user("prestamos@unicesar.edu.co", "8002", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=Role.objects.get(name="Responsable de préstamos"))
    return user


def make_tablet(code, **fields):
    return Tablet.objects.create(
        internal_code=code, serial=f"SN-{code}", model="Galaxy Tab A8", **fields
    )


def make_loan(tablet, user, day=NEXT_MONDAY, start=EIGHT, end=TEN, status=RequestStatus.APPROVED):
    """A loan written directly, for states the services reach only over time."""
    service_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.TABLET_LOAN, status=status
    )
    return TabletLoan.objects.create(
        service_request=service_request,
        tablet=tablet,
        reserved_date=day,
        start_time=start,
        due_date=day,
        due_time=end,
        conditions_accepted=True,
    )
