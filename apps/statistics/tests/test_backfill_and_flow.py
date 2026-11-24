"""HU-25 · Registros de solicitudes antiguas y recorrido completo con «Mis solicitudes»."""

import datetime
from io import StringIO

import pytest
from django.core import mail
from django.core.management import CommandError, call_command
from django.urls import reverse

from apps.core.models import RequestStatus, UserType
from apps.spaces.models import Space, SpaceReservation, SpaceSchedule
from apps.spaces.services import create_space_reservation
from apps.statistics.models import StatisticalRecord
from apps.tablets.tests.conftest import make_loan, make_tablet
from apps.trainings.tests.conftest import (
    a_business_day,
    client_for,
    make_line,
    make_training,
    make_user,
)

pytestmark = pytest.mark.django_db


def backfill():
    out = StringIO()
    call_command("backfill_usage", stdout=out)
    return out.getvalue()


class TestBackfill:
    def test_creates_the_missing_records_once(self):
        user = make_user("estudiante@unicesar.edu.co", program="Derecho")
        training = make_training(user, status=RequestStatus.COMPLETED)
        loan = make_loan(make_tablet("T-01"), user)

        assert "creados: 2" in backfill()
        assert "creados: 0" in backfill()

        assert StatisticalRecord.objects.count() == 2
        record = StatisticalRecord.objects.get(service_request=training.service_request)
        assert record.final_status == RequestStatus.COMPLETED
        assert record.program == "Derecho"
        assert StatisticalRecord.objects.filter(service_request=loan.service_request).exists()

    def test_failures_end_with_an_error(self, monkeypatch):
        make_training(make_user("estudiante@unicesar.edu.co"))

        def broken(*args, **kwargs):
            raise RuntimeError("database is down")

        monkeypatch.setattr(StatisticalRecord.objects, "update_or_create", broken)

        with pytest.raises(CommandError, match="1 solicitud"):
            backfill()


def test_full_flow_training_to_my_requests(django_capture_on_commit_callbacks):
    """Request a training → e-mail → usage record → it shows in «Mis solicitudes»."""
    user = make_user("estudiante@unicesar.edu.co", program="Ingeniería de Sistemas")
    client = client_for(user)

    with django_capture_on_commit_callbacks(execute=True):
        created = client.post(
            reverse("trainings:request-list"),
            {
                "training_line": make_line().pk,
                "modality": "VIRTUAL",
                "desired_date": a_business_day().isoformat(),
                "desired_time": "10:00",
                "objective": "Buscar en Scopus",
                "group_or_subject": "Ingeniería 5A",
                "accept_terms": True,
                "estimated_participants": 20,
            },
        )

    assert created.status_code == 201
    request_id = created.json()["id"]
    assert mail.outbox[0].to == [user.email]
    assert StatisticalRecord.objects.get(service_request_id=request_id).program == (
        "Ingeniería de Sistemas"
    )
    mine = client.get(reverse("core:my-request-list")).json()["results"]
    assert [(row["id"], row["status_label"]) for row in mine] == [(request_id, "Pendiente")]


def test_a_statistics_failure_does_not_break_the_reservation(
    monkeypatch, django_capture_on_commit_callbacks
):
    user = make_user("docente@unicesar.edu.co", user_type=UserType.TEACHER)
    space = Space.objects.create(name="Sala 1", capacity=10)
    for day in range(7):
        SpaceSchedule.objects.create(
            space=space, day_of_week=day, start_time="08:00", end_time="20:00"
        )

    def broken(*args, **kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(StatisticalRecord.objects, "update_or_create", broken)

    with django_capture_on_commit_callbacks(execute=True):
        result = create_space_reservation(
            user, space, a_business_day(), datetime.time(10), datetime.time(12), 4
        )

    assert result["valid"]
    assert SpaceReservation.objects.count() == 1
    assert not StatisticalRecord.objects.exists()
