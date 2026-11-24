"""2.1.0 · Indicadores de calidad (tabla 2.7): sede, temática, tiempos, tablets, calificación,
día de la semana y asistentes."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import (
    AttendanceRecord,
    Campus,
    RequestStatus,
    RequestType,
    ServiceRequest,
    ServiceRequestHistory,
)
from apps.statistics.models import StatisticalRecord
from apps.statistics.services import response_hours
from apps.statistics.tests.test_reports_api import DAY, PERIOD, at, make_record
from apps.trainings.tests.conftest import client_for, make_user

pytestmark = pytest.mark.django_db

SUMMARY_URL = reverse("statistics:summary")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: datetime.date(2026, 11, 30))


@pytest.fixture
def admin_client():
    return client_for(make_user("admin@unicesar.edu.co", role="administrador"))


def test_summary_has_the_quality_indicators(admin_client):
    # 2026-10-15 is a Thursday.
    make_record(campus="Aguachica", topic="Normas APA", rating=5, response_hours=2.0)
    make_record(
        request_type=RequestType.ADVISORY,
        campus="Valledupar",
        topic="Normas APA",
        rating=3,
        response_hours=4.0,
    )
    make_record(request_type=RequestType.TABLET_LOAN, campus="Valledupar", loan_hours=2.5)
    make_record(request_type=RequestType.TABLET_LOAN, loan_hours=0.5, start_datetime=at(DAY, 16))

    body = admin_client.get(SUMMARY_URL, PERIOD).json()

    assert body["by_campus"] == {
        "labels": ["Valledupar", "Aguachica", "No informado"],
        "values": [2, 1, 1],
    }
    assert body["by_topic"] == {"labels": ["Normas APA"], "values": [2]}
    assert body["by_weekday"]["labels"][3] == "Jueves"
    assert body["by_weekday"]["values"][3] == 4
    assert body["response_hours"] == {"labels": ["Asesoría", "Capacitación"], "values": [4.0, 2.0]}
    assert body["tablet_loans"] == {
        "returned": 2,
        "average_hours": 1.5,
        "standard_hours": 3,
        "up_to_standard": 2,
        "under_one_hour": 1,
    }
    assert (body["average_rating"], body["rated"]) == (4.0, 2)


def test_filter_by_campus(admin_client):
    make_record(campus="Aguachica")
    make_record(campus="Valledupar")
    assert admin_client.get(SUMMARY_URL, {**PERIOD, "campus": "Aguachica"}).json()["total"] == 1


def test_attendees_count(admin_client):
    student = make_user("ana@unicesar.edu.co")
    service_request = ServiceRequest.objects.create(
        requester=student, request_type=RequestType.TRAINING, status=RequestStatus.COMPLETED
    )
    make_record(service_request=service_request)
    AttendanceRecord.objects.create(service_request=service_request, user=student, full_name="ANA")
    AttendanceRecord.objects.create(service_request=service_request, full_name="PEDRO")

    body = admin_client.get(SUMMARY_URL, PERIOD).json()

    assert body["attendees"] == 2
    assert body["attendees_by_service"] == {"labels": ["Capacitación"], "values": [2]}


def test_response_hours_is_the_staffs_first_answer():
    student = make_user("ana@unicesar.edu.co")
    staff = make_user("admin@unicesar.edu.co", role="administrador")
    service_request = ServiceRequest.objects.create(
        requester=student, request_type=RequestType.SPACE_RESERVATION, status=RequestStatus.APPROVED
    )
    created = service_request.created_at
    for who, status, hours in [
        (student, RequestStatus.PENDING, 0),  # the request itself
        (staff, RequestStatus.APPROVED, 3),
        (staff, RequestStatus.COMPLETED, 30),
    ]:
        entry = ServiceRequestHistory.objects.create(
            request=service_request, new_status=status, changed_by=who
        )
        ServiceRequestHistory.objects.filter(pk=entry.pk).update(
            created_at=created + datetime.timedelta(hours=hours)
        )

    assert response_hours(service_request) == 3.0


def test_the_record_takes_the_campus_of_the_request(django_capture_on_commit_callbacks):
    """«Tus datos» of the request win over the profile."""
    from apps.spaces.models import Space, SpaceReservation

    teacher = make_user("docente@unicesar.edu.co", campus=Campus.VALLEDUPAR)
    with django_capture_on_commit_callbacks(execute=True):
        service_request = ServiceRequest.objects.create(
            requester=teacher,
            request_type=RequestType.SPACE_RESERVATION,
            status=RequestStatus.PENDING,
        )
        SpaceReservation.objects.create(
            service_request=service_request,
            space=Space.objects.create(name="Sala", capacity=4),
            date=DAY,
            start_time=datetime.time(10),
            end_time=datetime.time(11),
            purpose="Reunión",
            estimated_attendees=2,
            campus=Campus.AGUACHICA,
        )
        from apps.statistics.services import record_usage

        record_usage(service_request)

    assert StatisticalRecord.objects.get(service_request=service_request).campus == "Aguachica"
