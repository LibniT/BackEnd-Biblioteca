"""Booked appointments without a record are closed once the slot ends; the facilitator
can still record the real result afterwards."""

import datetime

import pytest
from django.utils import timezone

from apps.advisories.services import (
    UNRECORDED_REASON,
    close_unrecorded_appointments,
    record_appointment,
)
from apps.core.models import RequestStatus, ServiceRequest
from apps.notifications.models import Notification
from apps.statistics.models import StatisticalRecord

from .conftest import NEXT_MONDAY, make_appointment, make_schedule, make_slot

pytestmark = pytest.mark.django_db

YESTERDAY = timezone.localdate() - datetime.timedelta(days=1)
EIGHT, NINE = datetime.time(8), datetime.time(9)


@pytest.fixture
def schedule(topic, facilitator):
    return make_schedule(topic, facilitator)


def status_of(appointment):
    return ServiceRequest.objects.get(pk=appointment.service_request_id).status


def test_an_unrecorded_appointment_is_completed_without_inventing_attendance(
    schedule, student, django_capture_on_commit_callbacks
):
    appointment = make_appointment(make_slot(schedule, YESTERDAY, EIGHT, NINE), student)

    with django_capture_on_commit_callbacks(execute=True):
        assert close_unrecorded_appointments() == (1, 0)

    service_request = ServiceRequest.objects.get(pk=appointment.service_request_id)
    assert service_request.status == RequestStatus.COMPLETED
    assert service_request.closed_at is not None
    last = service_request.history.last()
    assert (last.changed_by, last.reason) == (None, UNRECORDED_REASON)
    appointment.refresh_from_db()
    assert appointment.attended is None
    assert not Notification.objects.filter(service_request=service_request).exists()
    assert StatisticalRecord.objects.get(service_request=service_request).final_status == (
        RequestStatus.COMPLETED
    )


def test_the_facilitator_can_still_record_it(schedule, student, facilitator):
    appointment = make_appointment(make_slot(schedule, YESTERDAY, EIGHT, NINE), student)
    close_unrecorded_appointments()

    record_appointment(appointment, facilitator, attended=False, result="No llegó")

    appointment.refresh_from_db()
    assert (appointment.attended, appointment.result) == (False, "No llegó")
    assert status_of(appointment) == RequestStatus.COMPLETED


def test_it_waits_until_the_slot_ends(schedule, student, monkeypatch):
    today = timezone.localdate()
    appointment = make_appointment(make_slot(schedule, today, EIGHT, NINE), student)

    def at(hour, minute=0):
        moment = timezone.make_aware(datetime.datetime.combine(today, datetime.time(hour, minute)))
        monkeypatch.setattr(timezone, "now", lambda: moment)
        monkeypatch.setattr(timezone, "localtime", lambda value=None: moment)

    at(8, 59)
    assert close_unrecorded_appointments() == (0, 0)
    at(9)
    assert close_unrecorded_appointments() == (1, 0)
    assert status_of(appointment) == RequestStatus.COMPLETED


@pytest.mark.parametrize("status", [RequestStatus.CANCELLED, RequestStatus.COMPLETED])
def test_cancelled_or_recorded_appointments_are_left_alone(schedule, student, status):
    appointment = make_appointment(make_slot(schedule, YESTERDAY, EIGHT, NINE), student, status)

    assert close_unrecorded_appointments() == (0, 0)
    assert ServiceRequest.objects.get(pk=appointment.service_request_id).history.count() == 0


def test_a_future_appointment_is_left_alone(schedule, student):
    appointment = make_appointment(make_slot(schedule, NEXT_MONDAY, EIGHT, NINE), student)

    assert close_unrecorded_appointments() == (0, 0)
    assert status_of(appointment) == RequestStatus.APPROVED
