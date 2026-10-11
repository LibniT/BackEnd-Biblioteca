"""Rules that the database itself must enforce, whatever the API or the frontend do."""

import datetime

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.advisories.models import (
    AdvisorySchedule,
    AdvisoryScheduleException,
    AdvisoryTopic,
    ExceptionType,
)
from apps.core.models import Modality, RequestStatus, RequestType, ServiceRequest, UserType
from apps.spaces.models import Space, SpaceBlock, SpaceReservation
from apps.system_config.models import AcademicPeriod, GeneralParameter, Holiday, ParameterDataType
from apps.tablets.models import Tablet, TabletLoan

pytestmark = pytest.mark.django_db

T = datetime.time
D = datetime.date


@pytest.fixture
def user():
    return get_user_model().objects.create_user(
        email="ana@unicesar.edu.co",
        institutional_id="1001",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.STUDENT,
    )


def new_request(user, request_type):
    return ServiceRequest.objects.create(requester=user, request_type=request_type)


def test_request_starts_pending(user):
    assert new_request(user, RequestType.TRAINING).status == RequestStatus.PENDING


def test_space_reservation_end_after_start(user):
    space = Space.objects.create(name="Sala de Juntas", capacity=12)
    with pytest.raises(IntegrityError), transaction.atomic():
        SpaceReservation.objects.create(
            service_request=new_request(user, RequestType.SPACE_RESERVATION),
            space=space,
            date=D(2026, 10, 20),
            start_time=T(10),
            end_time=T(9),
            purpose="Reunión",
            estimated_attendees=5,
        )


def test_space_capacity_must_be_positive():
    with pytest.raises(IntegrityError), transaction.atomic():
        Space.objects.create(name="Hemeroteca", capacity=0)


def test_space_block_is_full_day_or_has_valid_hours():
    space = Space.objects.create(name="Hemeroteca", capacity=30)
    SpaceBlock.objects.create(
        space=space, start_date=D(2026, 11, 2), end_date=D(2026, 11, 3), reason="Evento"
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        SpaceBlock.objects.create(
            space=space,
            start_date=D(2026, 11, 2),
            end_date=D(2026, 11, 2),
            start_time=T(8),
            reason="Solo hora de inicio",
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        SpaceBlock.objects.create(
            space=space, start_date=D(2026, 11, 5), end_date=D(2026, 11, 4), reason="Cruzadas"
        )


def test_tablet_loan_requires_accepted_conditions(user):
    with pytest.raises(IntegrityError), transaction.atomic():
        TabletLoan.objects.create(
            service_request=new_request(user, RequestType.TABLET_LOAN),
            reserved_date=D(2026, 10, 20),
            start_time=T(8),
            due_date=D(2026, 10, 20),
            due_time=T(12),
            conditions_accepted=False,
        )


def test_tablet_loan_due_after_start(user):
    with pytest.raises(IntegrityError), transaction.atomic():
        TabletLoan.objects.create(
            service_request=new_request(user, RequestType.TABLET_LOAN),
            reserved_date=D(2026, 10, 20),
            start_time=T(12),
            due_date=D(2026, 10, 20),
            due_time=T(8),
            conditions_accepted=True,
        )
    overnight = TabletLoan.objects.create(
        service_request=new_request(user, RequestType.TABLET_LOAN),
        reserved_date=D(2026, 10, 20),
        start_time=T(16),
        due_date=D(2026, 10, 21),
        due_time=T(8),
        conditions_accepted=True,
    )
    assert overnight.tablet is None


def test_tablet_code_and_serial_are_unique():
    Tablet.objects.create(internal_code="TAB-01", serial="SN001", model="Galaxy Tab A9")
    with pytest.raises(IntegrityError), transaction.atomic():
        Tablet.objects.create(internal_code="TAB-01", serial="SN002", model="Galaxy Tab A9")
    with pytest.raises(IntegrityError), transaction.atomic():
        Tablet.objects.create(internal_code="TAB-02", serial="SN001", model="Galaxy Tab A9")


def test_advisory_schedule_dates_and_partial_exception(user):
    topic = AdvisoryTopic.objects.create(name="Normas APA")
    common = {
        "topic": topic,
        "facilitator": user,
        "start_time": T(8),
        "end_time": T(12),
        "slot_duration": 30,
        "modality": Modality.IN_PERSON,
    }
    with pytest.raises(IntegrityError), transaction.atomic():
        AdvisorySchedule.objects.create(
            start_date=D(2026, 11, 30), end_date=D(2026, 11, 1), **common
        )
    schedule = AdvisorySchedule.objects.create(
        start_date=D(2026, 11, 1), end_date=D(2026, 11, 30), **common
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        AdvisoryScheduleException.objects.create(
            schedule=schedule,
            date=D(2026, 11, 10),
            exception_type=ExceptionType.PARTIAL,
            start_time=T(9),
        )


def test_academic_period_dates_and_unique_holiday():
    with pytest.raises(IntegrityError), transaction.atomic():
        AcademicPeriod.objects.create(
            name="2026-2", start_date=D(2026, 12, 1), end_date=D(2026, 8, 1)
        )
    Holiday.objects.create(date=D(2026, 12, 8), name="Inmaculada Concepción")
    with pytest.raises(IntegrityError), transaction.atomic():
        Holiday.objects.create(date=D(2026, 12, 8), name="Duplicado")


def test_general_parameter_typed_value():
    hours = GeneralParameter(
        code="min-cancel-hours", value="24", data_type=ParameterDataType.INTEGER
    )
    assert hours.typed_value == 24
    flag = GeneralParameter(code="allow-weekends", value="no", data_type=ParameterDataType.BOOLEAN)
    assert flag.typed_value is False
    bad = GeneralParameter(code="bad", value="veinte", data_type=ParameterDataType.INTEGER)
    with pytest.raises(ValidationError):
        bad.full_clean()
