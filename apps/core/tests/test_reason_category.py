"""Closed reason of rejections and cancellations (Power BI contract, Motivo_Categoria).

The staff choose it when they reject or cancel; the system sets it when the requester
cancels, a block takes a reservation or an automatic job closes one.
"""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.advisories.tests.conftest import make_appointment
from apps.core.models import (
    ReasonCategory,
    RequestStatus,
    Role,
    ServiceRequest,
    ServiceRequestHistory,
    UserRole,
    UserType,
)
from apps.spaces import services as space_services
from apps.spaces.models import Space, SpaceReservation
from apps.tablets import services as tablet_services
from apps.tablets.tests.conftest import make_loan, make_tablet
from apps.trainings.tests.conftest import client_for, make_training, make_user

pytestmark = pytest.mark.django_db

FAR = timezone.localdate() + datetime.timedelta(days=30)


def last_history(service_request_id) -> ServiceRequestHistory:
    return ServiceRequestHistory.objects.filter(request=service_request_id).last()


def category_of(service_request_id) -> str:
    return last_history(service_request_id).reason_category


@pytest.fixture
def admin():
    return make_user("admin@unicesar.edu.co", role="administrador")


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


@pytest.fixture
def student():
    return make_user("ana@unicesar.edu.co")


@pytest.fixture
def teacher():
    return make_user("profe@unicesar.edu.co", user_type=UserType.TEACHER)


# --- Advisories ---------------------------------------------------------------------


class TestAdvisories:
    @pytest.fixture
    def topic(self):
        from apps.advisories.models import AdvisoryTopic

        return AdvisoryTopic.objects.create(name="Normas APA")

    def test_reject_keeps_the_staff_category(self, admin_client, student, topic):
        appointment = make_appointment(student, topic)
        response = admin_client.post(
            reverse("advisories:manage-appointment-reject", args=[appointment.pk]),
            {"reason": "No hay facilitador ese día", "reason_category": "NOT_AVAILABLE"},
        )

        assert response.status_code == 200
        history = last_history(appointment.service_request_id)
        assert history.reason_category == ReasonCategory.NOT_AVAILABLE
        assert history.reason == "No hay facilitador ese día"  # the written one stays

    def test_reject_cannot_say_the_user_cancelled(self, admin_client, student, topic):
        appointment = make_appointment(student, topic)
        response = admin_client.post(
            reverse("advisories:manage-appointment-reject", args=[appointment.pk]),
            {"reason": "x", "reason_category": "CANCELLED_BY_USER"},
        )

        assert response.status_code == 400
        assert "reason_category" in response.json()
        assert ServiceRequest.objects.get(pk=appointment.service_request_id).status == (
            RequestStatus.PENDING
        )

    def test_the_category_is_optional_for_now(self, admin_client, student, topic):
        appointment = make_appointment(student, topic)
        response = admin_client.post(
            reverse("advisories:manage-appointment-reject", args=[appointment.pk]),
            {"reason": "Sin cupo"},
        )

        assert response.status_code == 200
        assert category_of(appointment.service_request_id) == ""

    def test_staff_cancel_may_say_the_user_asked(self, admin_client, student, topic):
        appointment = make_appointment(student, topic)
        response = admin_client.post(
            reverse("advisories:manage-appointment-cancel", args=[appointment.pk]),
            {"reason": "Llamó a cancelar", "reason_category": "CANCELLED_BY_USER"},
        )

        assert response.status_code == 200
        assert category_of(appointment.service_request_id) == ReasonCategory.CANCELLED_BY_USER

    def test_own_cancel_is_cancelled_by_user(self, student, topic):
        appointment = make_appointment(student, topic)
        response = client_for(student).post(
            reverse("advisories:appointment-cancel", args=[appointment.pk]), {}
        )

        assert response.status_code == 200
        assert category_of(appointment.service_request_id) == ReasonCategory.CANCELLED_BY_USER


# --- Spaces -------------------------------------------------------------------------


@pytest.fixture
def space():
    return Space.objects.create(name="Sala de Juntas", capacity=10)


def make_reservation(space, requester, day=FAR, status=RequestStatus.PENDING, start=9):
    service_request = ServiceRequest.objects.create(
        requester=requester, request_type="SPACE_RESERVATION", status=status
    )
    return SpaceReservation.objects.create(
        service_request=service_request,
        space=space,
        date=day,
        start_time=datetime.time(start, 0),
        end_time=datetime.time(start + 2, 0),
        purpose="Reunión de semillero",
        estimated_attendees=5,
    )


class TestSpaces:
    @pytest.fixture
    def manager(self):
        user = make_user("gestor@unicesar.edu.co", user_type=UserType.ADMINISTRATIVE)
        UserRole.objects.create(user=user, role=Role.objects.get(code="gestor_espacios"))
        return client_for(user)

    def test_reject_and_cancel_keep_the_staff_category(self, manager, teacher, space):
        rejected = make_reservation(space, teacher)
        cancelled = make_reservation(space, teacher, start=14)

        reject = manager.post(
            reverse("spaces:manage-reservation-reject", args=[rejected.pk]),
            {"reason": "Excede el aforo", "reason_category": "OVER_CAPACITY"},
        )
        cancel = manager.post(
            reverse("spaces:manage-reservation-cancel", args=[cancelled.pk]),
            {"reason": "Mantenimiento", "reason_category": "OTHER"},
        )

        assert (reject.status_code, cancel.status_code) == (200, 200)
        assert category_of(rejected.service_request_id) == ReasonCategory.OVER_CAPACITY
        assert category_of(cancelled.service_request_id) == ReasonCategory.OTHER

    def test_an_unknown_category_is_rejected(self, manager, teacher, space):
        reservation = make_reservation(space, teacher)
        response = manager.post(
            reverse("spaces:manage-reservation-reject", args=[reservation.pk]),
            {"reason": "x", "reason_category": "NO_DISPONIBLE"},
        )

        assert response.status_code == 400
        assert "reason_category" in response.json()

    def test_system_categories_cannot_be_chosen(self, manager, teacher, space):
        reservation = make_reservation(space, teacher)
        response = manager.post(
            reverse("spaces:manage-reservation-cancel", args=[reservation.pk]),
            {"reason": "x", "reason_category": "EXPIRED_UNAPPROVED"},
        )
        assert response.status_code == 400

    def test_own_cancel_is_cancelled_by_user(self, teacher, space):
        reservation = make_reservation(space, teacher)
        space_services.cancel_own_reservation(reservation, teacher)
        assert category_of(reservation.service_request_id) == ReasonCategory.CANCELLED_BY_USER

    def test_a_block_cancels_with_institutional_block(self, admin, teacher, space):
        reservation = make_reservation(space, teacher, status=RequestStatus.APPROVED)
        space_services.create_space_block(space, FAR, FAR, None, None, "Grados", admin)
        assert category_of(reservation.service_request_id) == ReasonCategory.INSTITUTIONAL_BLOCK

    def test_an_unapproved_reservation_that_started_expires(self, teacher, space):
        reservation = make_reservation(space, teacher)
        after_start = datetime.datetime.combine(FAR, datetime.time(9, 30))
        space_services._close_past_reservation(reservation, after_start)
        assert category_of(reservation.service_request_id) == ReasonCategory.EXPIRED_UNAPPROVED


# --- Tablets ------------------------------------------------------------------------


class TestTablets:
    def test_staff_cancel_keeps_the_category(self, admin_client, student):
        loan = make_loan(make_tablet("TAB-01"), student, day=FAR)
        response = admin_client.post(
            reverse("tablets:manage-loan-cancel", args=[loan.pk]),
            {"reason": "Tablet dañada", "reason_category": "NOT_AVAILABLE"},
        )

        assert response.status_code == 200
        assert category_of(loan.service_request_id) == ReasonCategory.NOT_AVAILABLE

    def test_staff_may_close_a_loan_nobody_picked_up(self, admin_client, student):
        loan = make_loan(make_tablet("TAB-04"), student, day=FAR)
        response = admin_client.post(
            reverse("tablets:manage-loan-cancel", args=[loan.pk]),
            {"reason": "No vino", "reason_category": "NOT_PICKED_UP"},
        )

        assert response.status_code == 200
        assert category_of(loan.service_request_id) == ReasonCategory.NOT_PICKED_UP

    def test_own_cancel_is_cancelled_by_user(self, student):
        loan = make_loan(make_tablet("TAB-02"), student, day=FAR)
        response = client_for(student).post(reverse("tablets:loan-cancel", args=[loan.pk]), {})

        assert response.status_code == 200
        assert category_of(loan.service_request_id) == ReasonCategory.CANCELLED_BY_USER

    def test_a_loan_nobody_picked_up(self, student):
        yesterday = timezone.localdate() - datetime.timedelta(days=1)
        loan = make_loan(make_tablet("TAB-03"), student, day=yesterday)
        tablet_services._close_unclaimed_loan(loan)
        assert category_of(loan.service_request_id) == ReasonCategory.NOT_PICKED_UP


# --- Trainings ----------------------------------------------------------------------


class TestTrainings:
    def test_reject_and_cancel_keep_the_staff_category(self, admin_client, teacher):
        rejected = make_training(teacher)
        cancelled = make_training(teacher)

        reject = admin_client.post(
            reverse("trainings:request-manage-reject", args=[rejected.service_request_id]),
            {"reason": "No es académica", "reason_category": "NOT_ACADEMIC"},
        )
        cancel = admin_client.post(
            reverse("trainings:request-manage-cancel", args=[cancelled.service_request_id]),
            {"reason": "Bloqueo", "reason_category": "INSTITUTIONAL_BLOCK"},
        )

        assert (reject.status_code, cancel.status_code) == (200, 200)
        assert category_of(rejected.service_request_id) == ReasonCategory.NOT_ACADEMIC
        assert category_of(cancelled.service_request_id) == ReasonCategory.INSTITUTIONAL_BLOCK

    def test_own_cancel_is_cancelled_by_user_even_if_sent(self, teacher):
        training = make_training(teacher)
        response = client_for(teacher).post(
            reverse("trainings:request-cancel", args=[training.service_request_id]),
            {"reason": "Ya no lo necesito", "reason_category": "OTHER"},
        )

        assert response.status_code == 200
        assert category_of(training.service_request_id) == ReasonCategory.CANCELLED_BY_USER

    def test_other_actions_leave_no_category(self, admin_client, teacher):
        training = make_training(teacher)
        response = admin_client.post(
            reverse("trainings:request-manage-approve", args=[training.service_request_id]),
            {"reason": "Listo", "reason_category": "OTHER"},
        )

        assert response.status_code == 200
        assert category_of(training.service_request_id) == ""
