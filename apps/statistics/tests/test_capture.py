"""HU-25 · Cada módulo registra el uso al crear una solicitud y al cambiar su estado."""

import datetime

import pytest
from django.utils import timezone

from apps.advisories.models import AdvisoryTopic
from apps.advisories.services import (
    approve_appointment,
    cancel_appointment,
    request_appointment,
)
from apps.core.models import Modality, RequestStatus, RequestType, UserType
from apps.spaces.models import Space, SpaceSchedule
from apps.spaces.services import (
    approve_reservation,
    cancel_reservation,
    create_space_reservation,
    modify_space_reservation,
)
from apps.statistics.models import StatisticalRecord
from apps.tablets.models import DeviceCondition, Tablet
from apps.tablets.services import deliver_loan, request_loan, return_loan
from apps.tablets.tests.conftest import EIGHT, LOAN_DAY, make_tablet
from apps.trainings.tests.conftest import a_business_day, make_user

pytestmark = pytest.mark.django_db


def record_of(service_request):
    return StatisticalRecord.objects.get(service_request=service_request)


@pytest.fixture
def run(django_capture_on_commit_callbacks):
    """Run `action` and the on-commit callbacks it leaves (e-mails, usage records)."""

    def _run(action, *args, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return action(*args, **kwargs)

    return _run


@pytest.fixture
def student():
    return make_user("estudiante@unicesar.edu.co", program="Derecho", semester="4")


@pytest.fixture
def staff():
    return make_user("personal@unicesar.edu.co", role="administrador")


class TestSpaces:
    @pytest.fixture
    def student(self):
        """Students do not reserve spaces (answer 1.3): the requester here is a teacher."""
        return make_user(
            "docente@unicesar.edu.co", user_type=UserType.TEACHER, program="Derecho", semester="4"
        )

    @pytest.fixture
    def reservation(self, run, student):
        space = Space.objects.create(name="Sala 1", capacity=10)
        for day in range(7):
            SpaceSchedule.objects.create(
                space=space, day_of_week=day, start_time="08:00", end_time="20:00"
            )
        result = run(
            create_space_reservation,
            student,
            space,
            a_business_day(),
            datetime.time(10),
            datetime.time(12),
            4,
            purpose="Estudio en grupo",
        )
        assert result["valid"], result
        return result["reservation"]

    def test_creation_is_recorded(self, reservation):
        record = record_of(reservation.service_request)
        assert record.request_type == RequestType.SPACE_RESERVATION
        assert record.program == "Derecho"
        assert record.purpose == "Estudio en grupo"
        assert record.modality == Modality.IN_PERSON
        assert record.final_status == RequestStatus.PENDING

    def test_approval_updates_the_status(self, run, reservation, staff):
        run(approve_reservation, reservation, staff)

        assert record_of(reservation.service_request).final_status == RequestStatus.APPROVED

    def test_cancellation_updates_the_status(self, run, reservation, staff):
        run(cancel_reservation, reservation, staff, "Mantenimiento")

        assert record_of(reservation.service_request).final_status == RequestStatus.CANCELLED

    def test_modification_updates_the_hours(self, run, reservation, staff):
        run(
            modify_space_reservation,
            reservation,
            staff,
            {"start_time": datetime.time(14), "end_time": datetime.time(16)},
        )

        start = timezone.localtime(record_of(reservation.service_request).start_datetime)
        assert start.hour == 14


class TestAdvisories:
    @pytest.fixture
    def appointment(self, run, student):
        data = {
            "topic": AdvisoryTopic.objects.create(name="Normas APA"),
            "modality": Modality.VIRTUAL,
            "need_description": "Citar mi tesis",
            "desired_date": a_business_day(),
            "desired_time": datetime.time(10),
        }
        return run(request_appointment, student, data)

    def test_request_is_recorded(self, appointment):
        record = record_of(appointment.service_request)
        assert record.request_type == RequestType.ADVISORY
        assert record.purpose == "Citar mi tesis"
        assert record.modality == Modality.VIRTUAL
        assert record.final_status == RequestStatus.PENDING

    def test_approval_updates_status_and_hours(self, run, appointment, staff):
        run(
            approve_appointment,
            appointment,
            staff,
            scheduled_date=appointment.desired_date,
            start_time=datetime.time(14),
            virtual_link="https://meet.example.com/x",
        )

        record = record_of(appointment.service_request)
        assert record.final_status == RequestStatus.APPROVED
        assert timezone.localtime(record.start_datetime).hour == 14

    def test_cancellation_updates_the_status(self, run, appointment, student):
        run(cancel_appointment, appointment, student, by_requester=True)

        assert record_of(appointment.service_request).final_status == RequestStatus.CANCELLED


class TestTablets:
    @pytest.fixture
    def loan(self, run, student):
        make_tablet("T-01")
        return run(request_loan, student, LOAN_DAY, EIGHT)

    def test_request_is_recorded(self, loan):
        record = record_of(loan.service_request)
        assert record.request_type == RequestType.TABLET_LOAN
        assert record.semester == "4"
        assert record.final_status == RequestStatus.APPROVED

    def test_delivery_and_return_update_the_status(self, run, loan, staff):
        tablet = Tablet.objects.get(internal_code="T-01")
        run(deliver_loan, loan, staff, tablet=tablet, condition=DeviceCondition.GOOD)
        assert record_of(loan.service_request).final_status == RequestStatus.IN_PROGRESS

        run(return_loan, loan, staff, condition=DeviceCondition.GOOD)
        assert record_of(loan.service_request).final_status == RequestStatus.COMPLETED
