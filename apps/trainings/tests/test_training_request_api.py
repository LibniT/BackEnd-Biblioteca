"""HU-10 · Solicitar capacitación."""

import datetime

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import (
    Modality,
    RequestStatus,
    RequestType,
    ServiceRequest,
    User,
    UserType,
)
from apps.notifications.models import (
    EventType,
    Notification,
    NotificationStatus,
    NotificationTemplate,
)
from apps.system_config.business_days import MIN_NOTICE_PARAMETER
from apps.system_config.models import (
    AttentionSchedule,
    GeneralParameter,
    Holiday,
    ParameterDataType,
)
from apps.trainings.models import TrainingLine, TrainingRequest

pytestmark = pytest.mark.django_db

URL = reverse("trainings:request-list")


def weekday_from_today(weekday: int, min_days: int = 7) -> datetime.date:
    """First date with the given weekday (0 = Monday) at least `min_days` from today."""
    day = timezone.localdate() + datetime.timedelta(days=min_days)
    return day + datetime.timedelta(days=(weekday - day.weekday()) % 7)


@pytest.fixture
def user():
    return User.objects.create_user(
        email="docente@unicesar.edu.co",
        institutional_id="2001",
        first_name="Carlos",
        last_name="Gómez",
        user_type=UserType.TEACHER,
    )


@pytest.fixture
def auth_client(user):
    api = APIClient()
    api.force_authenticate(user=user)
    return api


@pytest.fixture
def line():
    return TrainingLine.objects.create(name="Bases de datos académicas")


@pytest.fixture
def payload(line):
    return {
        "modality": Modality.IN_PERSON,
        "training_line": line.pk,
        "desired_date": weekday_from_today(1).isoformat(),  # a Tuesday
        "desired_time": "10:00",
        "objective": "Aprender a buscar artículos en Scopus.",
        "group_or_subject": "Metodología de la investigación - Grupo 02",
        "accept_terms": True,
        "estimated_participants": 25,
    }


class TestCreate:
    def test_ca1_valid_request_is_pending_and_notified(self, auth_client, user, payload, line):
        response = auth_client.post(URL, payload, format="json")

        assert response.status_code == 201
        body = response.json()
        assert body["status"] == RequestStatus.PENDING
        assert body["status_display"] == "Pendiente"
        assert body["training_line"] == {"id": line.pk, "name": line.name}

        service_request = ServiceRequest.objects.get(pk=body["id"])
        assert service_request.requester == user
        assert service_request.request_type == RequestType.TRAINING
        assert service_request.history.get().new_status == RequestStatus.PENDING
        assert TrainingRequest.objects.get(service_request=service_request).objective

        notification = Notification.objects.get(service_request=service_request)
        assert notification.recipient_email == user.email
        assert notification.status == NotificationStatus.PENDING
        assert line.name in notification.body

    def test_ca1_the_e_mail_goes_out_after_the_commit(
        self, auth_client, user, payload, line, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            auth_client.post(URL, payload, format="json")

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [user.email]
        assert mail.outbox[0].subject == "Recibimos tu solicitud de capacitación"
        assert f"«{line.name}»" in mail.outbox[0].body
        assert Notification.objects.get().status == NotificationStatus.SENT

    def test_ca1_uses_the_configured_template(self, auth_client, payload):
        # notifications.0003 seeds this template; the administrator edits it.
        NotificationTemplate.objects.filter(
            event_type=EventType.REQUEST_CREATED, request_type=RequestType.TRAINING
        ).update(
            subject="Solicitud #{request_id} recibida",
            body="Hola {first_name}, tu solicitud para {training_line} está pendiente.",
        )
        response = auth_client.post(URL, payload, format="json")
        notification = Notification.objects.get()
        assert notification.subject == f"Solicitud #{response.json()['id']} recibida"
        assert notification.body.startswith("Hola Carlos")

    def test_ca2_missing_required_fields(self, auth_client):
        response = auth_client.post(URL, {}, format="json")
        assert response.status_code == 400
        assert set(response.json()) == {
            "modality",
            "training_line",
            "desired_date",
            "desired_time",
            "objective",
            "group_or_subject",
            "estimated_participants",
            "accept_terms",
        }
        assert ServiceRequest.objects.count() == 0

    def test_ca2_blank_text_is_rejected(self, auth_client, payload):
        payload["objective"] = ""
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 400
        assert "objective" in response.json()

    def test_participants_must_be_positive(self, auth_client, payload):
        payload["estimated_participants"] = 0
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 400
        assert response.json()["estimated_participants"] == ["Debe haber al menos 1 participante."]

    def test_inactive_line_is_rejected(self, auth_client, payload, line):
        line.is_active = False
        line.save()
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 400
        assert "training_line" in response.json()

    def test_requires_login(self, payload):
        assert APIClient().post(URL, payload, format="json").status_code == 401


class TestBusinessDays:
    def test_ca3_weekend_is_rejected_with_a_suggestion(self, auth_client, payload):
        saturday = weekday_from_today(5)
        payload["desired_date"] = saturday.isoformat()

        response = auth_client.post(URL, payload, format="json")

        assert response.status_code == 400
        message = response.json()["desired_date"][0]
        monday = saturday + datetime.timedelta(days=2)
        assert "no es un día hábil" in message
        assert monday.strftime("%d/%m/%Y") in message

    def test_ca3_holiday_is_rejected(self, auth_client, payload):
        tuesday = weekday_from_today(1)
        Holiday.objects.create(date=tuesday, name="Festivo de prueba")
        payload["desired_date"] = tuesday.isoformat()

        response = auth_client.post(URL, payload, format="json")

        assert response.status_code == 400
        wednesday = tuesday + datetime.timedelta(days=1)
        assert wednesday.strftime("%d/%m/%Y") in response.json()["desired_date"][0]

    def test_configured_saturday_service_is_a_business_day(self, auth_client, payload):
        for weekday in range(6):  # Monday to Saturday
            AttentionSchedule.objects.create(
                day_of_week=weekday,
                opening_time=datetime.time(7),
                closing_time=datetime.time(12),
            )
        payload["desired_date"] = weekday_from_today(5).isoformat()
        assert auth_client.post(URL, payload, format="json").status_code == 201

    def test_time_outside_attention_hours_is_rejected(self, auth_client, payload):
        AttentionSchedule.objects.create(
            day_of_week=1, opening_time=datetime.time(7), closing_time=datetime.time(9)
        )
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 400
        assert "desired_time" in response.json()

    def test_past_dates_are_rejected(self, auth_client, payload):
        payload["desired_date"] = (timezone.localdate() - datetime.timedelta(days=3)).isoformat()
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 400
        assert "anticipación" in response.json()["desired_date"][0]

    def test_minimum_notice_comes_from_general_parameters(self, auth_client, payload):
        # The parameter is seeded by migration system_config.0005; here it is changed.
        GeneralParameter.objects.update_or_create(
            code=MIN_NOTICE_PARAMETER,
            defaults={"value": "30", "data_type": ParameterDataType.INTEGER},
        )
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 400
        assert "30 día(s)" in response.json()["desired_date"][0]


class TestList:
    def test_lists_only_my_requests(self, auth_client, payload, line):
        auth_client.post(URL, payload, format="json")
        other = User.objects.create_user(
            email="otro@unicesar.edu.co",
            institutional_id="2002",
            first_name="Luisa",
            last_name="Díaz",
            user_type=UserType.STUDENT,
        )
        other_client = APIClient()
        other_client.force_authenticate(user=other)
        other_client.post(URL, payload, format="json")

        response = auth_client.get(URL)

        assert response.status_code == 200
        assert response.json()["count"] == 1
        assert response.json()["results"][0]["training_line"]["name"] == line.name
