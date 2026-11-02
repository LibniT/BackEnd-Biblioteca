"""Cancelling a tablet loan: the requester before the block, the loans staff any time."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import RequestStatus, ServiceRequest
from apps.notifications.models import EventType, Notification
from apps.statistics.models import StatisticalRecord
from apps.tablets import selectors

from .conftest import EIGHT, NEXT_MONDAY, TEN, client_for, make_loan, make_tablet, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def tablet():
    return make_tablet("TAB-01")


def own_url(loan):
    return reverse("tablets:loan-cancel", args=[loan.pk])


def staff_url(loan):
    return reverse("tablets:manage-loan-cancel", args=[loan.pk])


def status_of(loan):
    return ServiceRequest.objects.get(pk=loan.service_request_id).status


class TestRequesterCancels:
    def test_reserved_loan_before_its_block(
        self, student, tablet, django_capture_on_commit_callbacks
    ):
        loan = make_loan(tablet, student)

        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(student).post(own_url(loan))

        assert response.status_code == 200
        assert response.json()["status"] == RequestStatus.CANCELLED
        service_request = ServiceRequest.objects.get(pk=loan.service_request_id)
        assert service_request.closed_at is not None
        last = service_request.history.last()
        assert (last.new_status, last.changed_by, last.reason) == (
            RequestStatus.CANCELLED,
            student,
            "Cancelado por el usuario.",
        )
        assert Notification.objects.filter(
            service_request=service_request, event_type=EventType.REQUEST_CANCELLED
        ).exists()
        assert StatisticalRecord.objects.get(service_request=service_request).final_status == (
            RequestStatus.CANCELLED
        )

    def test_the_tablet_is_free_again(self, student, tablet):
        loan = make_loan(tablet, student)
        start = datetime.datetime.combine(NEXT_MONDAY, EIGHT)
        end = datetime.datetime.combine(NEXT_MONDAY, TEN)
        assert not selectors.available_tablets(start, end).exists()

        client_for(student).post(own_url(loan))

        assert list(selectors.available_tablets(start, end)) == [tablet]

    def test_someone_elses_loan_is_404(self, student, tablet):
        loan = make_loan(tablet, student)
        other = make_user("otro@unicesar.edu.co", "8009")

        assert client_for(other).post(own_url(loan)).status_code == 404
        assert status_of(loan) == RequestStatus.APPROVED

    def test_anonymous_is_401(self, student, tablet):
        assert APIClient().post(own_url(make_loan(tablet, student))).status_code == 401

    @pytest.mark.parametrize(
        "status",
        [
            RequestStatus.IN_PROGRESS,
            RequestStatus.OVERDUE,
            RequestStatus.COMPLETED,
            RequestStatus.CANCELLED,
        ],
    )
    def test_only_a_reserved_loan(self, student, tablet, status):
        loan = make_loan(tablet, student, status=status)

        assert client_for(student).post(own_url(loan)).status_code == 400
        assert status_of(loan) == status

    def test_not_after_the_block_started(self, student, tablet):
        yesterday = timezone.localdate() - datetime.timedelta(days=1)
        loan = make_loan(tablet, student, day=yesterday)

        response = client_for(student).post(own_url(loan))

        assert response.status_code == 400
        assert status_of(loan) == RequestStatus.APPROVED


class TestStaffCancels:
    def test_a_loan_nobody_picked_up(self, student, staff, tablet):
        yesterday = timezone.localdate() - datetime.timedelta(days=1)
        loan = make_loan(tablet, student, day=yesterday)

        response = client_for(staff).post(staff_url(loan), {"reason": "No se recogió"})

        assert response.status_code == 200
        assert status_of(loan) == RequestStatus.CANCELLED
        last = ServiceRequest.objects.get(pk=loan.service_request_id).history.last()
        assert (last.changed_by, last.reason) == (staff, "No se recogió")

    def test_the_reason_is_mandatory(self, student, staff, tablet):
        loan = make_loan(tablet, student)

        response = client_for(staff).post(staff_url(loan), {"reason": "  "})

        assert response.status_code == 400
        assert "reason" in response.json()
        assert status_of(loan) == RequestStatus.APPROVED

    def test_a_delivered_loan_cannot_be_cancelled(self, student, staff, tablet):
        loan = make_loan(tablet, student, status=RequestStatus.IN_PROGRESS)

        assert client_for(staff).post(staff_url(loan), {"reason": "x"}).status_code == 400

    def test_without_manage_loans_is_403(self, student, tablet):
        loan = make_loan(tablet, student)

        assert client_for(student).post(staff_url(loan), {"reason": "x"}).status_code == 403
        assert status_of(loan) == RequestStatus.APPROVED
