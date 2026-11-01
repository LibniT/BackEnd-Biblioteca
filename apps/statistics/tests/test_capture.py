"""HU-25 · Cada módulo registra el uso al crear una solicitud y al cambiar su estado."""

import datetime

import pytest
from django.utils import timezone

from apps.advisories.models import AdvisoryTopic
from apps.advisories.services import book_appointment, cancel_appointment, generate_slots
from apps.advisories.tests.conftest import make_schedule
from apps.core.models import Modality, RequestStatus, RequestType, UserType
from apps.spaces.models import Space, SpaceSchedule
from apps.spaces.services import (
    approve_reservation,
    cancel_reservation,
    create_space_reservation,
    modify_space_reservation,
)
from apps.statistics.models import StatisticalRecord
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
    return make_user("personal@unicesar.edu.co", role="Administrador")


class TestSpaces:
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
        facilitator = make_user("facilitador@unicesar.edu.co", user_type=UserType.TEACHER)
        schedule = make_schedule(
            AdvisoryTopic.objects.create(name="Normas APA"), facilitator, modality=Modality.VIRTUAL
        )
        generate_slots(schedule)
        return run(book_appointment, schedule.slots.first(), student, "Citar mi tesis")

    def test_booking_is_recorded(self, appointment):
        record = record_of(appointment.service_request)
        assert record.request_type == RequestType.ADVISORY
        assert record.purpose == "Citar mi tesis"
        assert record.modality == Modality.VIRTUAL
        assert record.final_status == RequestStatus.APPROVED

    def test_cancellation_updates_the_status(self, run, appointment, student):
        run(cancel_appointment, appointment, student)

        assert record_of(appointment.service_request).final_status == RequestStatus.CANCELLED
