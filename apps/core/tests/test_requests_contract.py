"""HU-08 · Formato común de «Mis solicitudes»: título, estado y fecha de cada servicio."""

import datetime

import pytest
from django.utils import timezone

from apps.advisories.models import AdvisoryTopic
from apps.advisories.tests.conftest import make_appointment, make_schedule, make_slot
from apps.core.models import (
    RequestStatus,
    RequestType,
    ServiceRequest,
    ServiceRequestHistory,
    UserType,
)
from apps.core.requests import request_detail, summarize, user_requests
from apps.spaces.models import Space, SpaceReservation
from apps.tablets.models import TabletLoan
from apps.tablets.tests.conftest import make_loan, make_tablet
from apps.trainings.tests.conftest import make_training, make_user

pytestmark = pytest.mark.django_db

DAY = datetime.date(2026, 11, 9)


def at(day, hour):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(hour)))


def make_space_reservation(user, status=RequestStatus.PENDING):
    service_request = ServiceRequest.objects.create(
        requester=user, request_type=RequestType.SPACE_RESERVATION, status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=Space.objects.get_or_create(name="Sala de estudio 1", capacity=8)[0],
        date=DAY,
        start_time=datetime.time(10),
        end_time=datetime.time(12),
        purpose="Estudio en grupo",
        estimated_attendees=4,
    )


def make_advisory(user, status=RequestStatus.APPROVED):
    facilitator = make_user(f"facilitador{ServiceRequest.objects.count()}@unicesar.edu.co")
    topic, _ = AdvisoryTopic.objects.get_or_create(name="Normas APA")
    slot = make_slot(make_schedule(topic, facilitator), DAY, datetime.time(14), datetime.time(15))
    return make_appointment(slot, user, status=status)


@pytest.fixture
def user():
    return make_user("estudiante@unicesar.edu.co")


class TestTitleAndDatePerService:
    def test_training(self, user):
        training = make_training(user, desired_date=DAY)

        summary = summarize(user_requests(user).get())

        assert summary.id == training.service_request_id
        assert summary.service == RequestType.TRAINING
        assert summary.service_label == "Capacitación"
        assert summary.title == "Capacitación: Bases de datos académicas"
        assert summary.status == RequestStatus.PENDING
        assert summary.status_label == "Pendiente"
        assert summary.scheduled_for == at(DAY, 10)

    def test_advisory(self, user):
        make_advisory(user)

        summary = summarize(user_requests(user).get())

        assert summary.title == "Asesoría: Normas APA"
        assert summary.status_label == "Aprobada"
        assert summary.scheduled_for == at(DAY, 14)

    def test_space_reservation(self, user):
        make_space_reservation(user)

        summary = summarize(user_requests(user).get())

        assert summary.title == "Reserva de espacio: Sala de estudio 1"
        assert summary.scheduled_for == at(DAY, 10)

    def test_tablet_loan(self, user):
        make_loan(make_tablet("T-07"), user, day=DAY, status=RequestStatus.COMPLETED)

        summary = summarize(user_requests(user).get())

        assert summary.title == "Préstamo de tablet T-07"
        assert summary.status_label == "Finalizada"
        assert summary.scheduled_for == at(DAY, 8)

    def test_tablet_loan_without_tablet(self, user):
        loan = make_loan(make_tablet("T-08"), user, day=DAY)
        TabletLoan.objects.filter(pk=loan.pk).update(tablet=None)

        assert summarize(user_requests(user).get()).title == "Préstamo de tablet"

    def test_request_without_detail_shows_the_service_name(self, user):
        ServiceRequest.objects.create(requester=user, request_type=RequestType.ADVISORY)

        summary = summarize(user_requests(user).get())

        assert (summary.title, summary.scheduled_for) == ("Asesoría", None)


class TestList:
    def test_only_the_users_requests_newest_first(self, user):
        older = make_training(user)
        newer = make_space_reservation(user)
        make_training(make_user("otro@unicesar.edu.co", user_type=UserType.TEACHER))

        ids = [request.pk for request in user_requests(user)]

        assert ids == [newer.service_request_id, older.service_request_id]

    def test_filters_by_status_and_service(self, user):
        make_training(user, status=RequestStatus.APPROVED)
        make_training(user, status=RequestStatus.PENDING)
        make_space_reservation(user, status=RequestStatus.APPROVED)

        assert user_requests(user, status=RequestStatus.APPROVED).count() == 2
        assert user_requests(user, service=RequestType.TRAINING).count() == 2
        assert (
            user_requests(user, status=RequestStatus.APPROVED, service=RequestType.TRAINING).count()
            == 1
        )

    def test_one_query_for_any_number_of_services(self, user, django_assert_num_queries):
        make_training(user)
        make_advisory(user)
        make_space_reservation(user)
        make_loan(make_tablet("T-09"), user, day=DAY)

        with django_assert_num_queries(1):
            summaries = [summarize(request) for request in user_requests(user)]

        assert len(summaries) == 4


class TestDetail:
    def test_includes_the_history(self, user, django_assert_num_queries):
        training = make_training(user)
        ServiceRequestHistory.objects.create(
            request=training.service_request,
            previous_status="",
            new_status=RequestStatus.PENDING,
            changed_by=user,
            reason="Solicitud creada por el usuario.",
        )

        with django_assert_num_queries(2):
            detail = request_detail(user, training.service_request_id)
            history = [(row.new_status, row.changed_by.email) for row in detail.history.all()]

        assert history == [(RequestStatus.PENDING, user.email)]

    def test_another_users_request_is_not_found(self, user):
        training = make_training(make_user("otro@unicesar.edu.co"))

        assert request_detail(user, training.service_request_id) is None

    def test_missing_request_is_not_found(self, user):
        assert request_detail(user, 999_999) is None
