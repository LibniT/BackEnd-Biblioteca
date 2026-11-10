"""HU-25 · Registro estadístico automático (CA1-CA3)."""

import datetime
import logging

import pytest
from django.db import transaction
from django.utils import timezone

from apps.advisories.models import AdvisoryTopic
from apps.advisories.tests.conftest import make_appointment, make_schedule, make_slot
from apps.core.models import (
    Modality,
    Permission,
    RequestStatus,
    RequestType,
    Role,
    ServiceRequest,
    User,
    UserType,
)
from apps.spaces.models import Space, SpaceReservation
from apps.statistics.models import NOT_INFORMED, StatisticalRecord
from apps.statistics.services import record_usage, update_usage_status
from apps.tablets.tests.conftest import make_loan, make_tablet
from apps.trainings.models import TrainingLine, TrainingRequest

pytestmark = pytest.mark.django_db

DAY = datetime.date(2026, 11, 9)


def make_user(email="ana@unicesar.edu.co", **profile):
    return User.objects.create_user(
        email=email,
        institutional_id=email.split("@")[0],
        first_name="Ana",
        last_name="Pérez",
        user_type=profile.pop("user_type", UserType.STUDENT),
        **profile,
    )


def make_training(user, **fields):
    service_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.TRAINING
    )
    values = {
        "training_line": TrainingLine.objects.create(name="Bases de datos"),
        "modality": Modality.VIRTUAL,
        "desired_date": DAY,
        "desired_time": datetime.time(9, 0),
        "objective": "Buscar artículos en Scopus",
        "group_or_subject": "Ingeniería 5A",
        "estimated_participants": 20,
        **fields,
    }
    return TrainingRequest.objects.create(service_request=service_request, **values)


def at(day, hour, minute=0):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(hour, minute)))


def capture(run, callbacks_fixture):
    with callbacks_fixture(execute=True):
        run()


class TestCA1RecordsTheOperation:
    def test_training_copies_profile_and_service_data(self, django_capture_on_commit_callbacks):
        user = make_user(
            program="Ingeniería de Sistemas", department="Facultad de Ingeniería", semester="6"
        )
        training = make_training(user)

        capture(lambda: record_usage(training.service_request), django_capture_on_commit_callbacks)

        record = StatisticalRecord.objects.get()
        assert record.user == user
        assert record.service_request == training.service_request
        assert record.request_type == RequestType.TRAINING
        assert record.user_type == UserType.STUDENT
        assert record.program == "Ingeniería de Sistemas"
        assert record.department == "Facultad de Ingeniería"
        assert record.semester == "6"
        assert record.purpose == "Buscar artículos en Scopus"
        assert record.modality == Modality.VIRTUAL
        assert record.start_datetime == at(DAY, 9)
        assert record.end_datetime is None
        assert record.final_status == RequestStatus.PENDING

    def test_advisory_takes_dates_and_modality_from_the_slot(
        self, django_capture_on_commit_callbacks
    ):
        user = make_user()
        facilitator = make_user("luis@unicesar.edu.co", user_type=UserType.TEACHER)
        topic = AdvisoryTopic.objects.create(name="Normas APA")
        schedule = make_schedule(topic, facilitator, modality=Modality.HYBRID)
        slot = make_slot(schedule, DAY, datetime.time(14), datetime.time(15))
        appointment = make_appointment(slot, user)

        capture(
            lambda: record_usage(appointment.service_request), django_capture_on_commit_callbacks
        )

        record = StatisticalRecord.objects.get()
        assert record.request_type == RequestType.ADVISORY
        assert record.purpose == "Revisar mi tesis"
        assert record.modality == Modality.HYBRID
        assert (record.start_datetime, record.end_datetime) == (at(DAY, 14), at(DAY, 15))
        assert record.final_status == RequestStatus.APPROVED

    def test_space_reservation_is_in_person(self, django_capture_on_commit_callbacks):
        user = make_user()
        service_request = ServiceRequest.objects.create(
            requester=user, request_type=RequestType.SPACE_RESERVATION
        )
        SpaceReservation.objects.create(
            service_request=service_request,
            space=Space.objects.create(name="Sala 1", capacity=8),
            date=DAY,
            start_time=datetime.time(10),
            end_time=datetime.time(12),
            purpose="Estudio en grupo",
            estimated_attendees=4,
        )

        capture(lambda: record_usage(service_request), django_capture_on_commit_callbacks)

        record = StatisticalRecord.objects.get()
        assert record.purpose == "Estudio en grupo"
        assert record.modality == Modality.IN_PERSON
        assert (record.start_datetime, record.end_datetime) == (at(DAY, 10), at(DAY, 12))

    def test_tablet_loan_uses_the_due_time_as_end(self, django_capture_on_commit_callbacks):
        loan = make_loan(make_tablet("T-01"), make_user(), day=DAY)

        capture(lambda: record_usage(loan.service_request), django_capture_on_commit_callbacks)

        record = StatisticalRecord.objects.get()
        assert record.purpose == ""
        assert record.modality == Modality.IN_PERSON
        assert (record.start_datetime, record.end_datetime) == (at(DAY, 8), at(DAY, 10))

    def test_request_without_detail_still_gets_a_record(self, django_capture_on_commit_callbacks):
        service_request = ServiceRequest.objects.create(
            requester=make_user(), request_type=RequestType.TRAINING
        )

        capture(lambda: record_usage(service_request), django_capture_on_commit_callbacks)

        record = StatisticalRecord.objects.get()
        assert record.purpose == ""
        assert record.start_datetime is None


class TestCA2MissingProfileData:
    def test_empty_profile_fields_are_saved_as_not_informed(
        self, django_capture_on_commit_callbacks
    ):
        training = make_training(make_user())

        capture(lambda: record_usage(training.service_request), django_capture_on_commit_callbacks)

        record = StatisticalRecord.objects.get()
        assert record.program == NOT_INFORMED
        assert record.department == NOT_INFORMED
        assert record.semester == NOT_INFORMED


class TestCA3AvailableForReports:
    def test_recording_twice_keeps_a_single_record(self, django_capture_on_commit_callbacks):
        training = make_training(make_user())

        capture(lambda: record_usage(training.service_request), django_capture_on_commit_callbacks)
        capture(lambda: record_usage(training.service_request), django_capture_on_commit_callbacks)

        assert StatisticalRecord.objects.count() == 1

    def test_status_update_keeps_the_profile_copy(self, django_capture_on_commit_callbacks):
        user = make_user(program="Derecho")
        training = make_training(user)
        capture(lambda: record_usage(training.service_request), django_capture_on_commit_callbacks)
        user.program = "Medicina"
        user.save()
        training.service_request.status = RequestStatus.COMPLETED
        training.service_request.save()

        capture(
            lambda: update_usage_status(training.service_request),
            django_capture_on_commit_callbacks,
        )

        record = StatisticalRecord.objects.get()
        assert record.final_status == RequestStatus.COMPLETED
        assert record.program == "Derecho"

    def test_status_update_without_record_creates_it(self, django_capture_on_commit_callbacks):
        training = make_training(make_user(program="Derecho"))

        capture(
            lambda: update_usage_status(training.service_request),
            django_capture_on_commit_callbacks,
        )

        assert StatisticalRecord.objects.get().program == "Derecho"

    def test_view_reports_permission_belongs_to_administrador(self):
        permission = Permission.objects.get(code="statistics.view_reports")
        assert Role.objects.filter(
            code="administrador", role_permissions__permission=permission
        ).exists()


class TestNeverBreaksTheOperation:
    def test_nothing_is_recorded_when_the_transaction_rolls_back(
        self, django_capture_on_commit_callbacks
    ):
        training = make_training(make_user())

        with django_capture_on_commit_callbacks() as callbacks:
            with pytest.raises(RuntimeError), transaction.atomic():
                record_usage(training.service_request)
                raise RuntimeError("the operation failed")

        assert callbacks == []
        assert not StatisticalRecord.objects.exists()

    def test_an_internal_error_is_logged_and_not_raised(
        self, django_capture_on_commit_callbacks, monkeypatch, caplog
    ):
        training = make_training(make_user())

        def broken(*args, **kwargs):
            raise RuntimeError("database is down")

        monkeypatch.setattr(StatisticalRecord.objects, "update_or_create", broken)
        with caplog.at_level(logging.ERROR, logger="apps.statistics.services"):
            capture(
                lambda: record_usage(training.service_request), django_capture_on_commit_callbacks
            )

        assert "Could not save the usage record" in caplog.text
        assert not StatisticalRecord.objects.exists()

    def test_a_deleted_request_is_skipped(self, django_capture_on_commit_callbacks):
        training = make_training(make_user())
        service_request = training.service_request
        with django_capture_on_commit_callbacks(execute=False) as callbacks:
            record_usage(service_request)
        service_request.delete()

        callbacks[0]()

        assert not StatisticalRecord.objects.exists()
