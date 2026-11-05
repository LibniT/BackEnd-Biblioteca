"""HU-28 · Textos de comunicaciones automáticas (plantillas de correo)."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import RequestType, Role, User, UserRole, UserType
from apps.core.rbac import ADMIN_ROLE_NAME
from apps.notifications.models import EventType, Notification, NotificationTemplate
from apps.notifications.services import notify

pytestmark = pytest.mark.django_db

LIST_URL = reverse("notifications:template-list")


def detail_url(pk):
    return reverse("notifications:template-detail", kwargs={"pk": pk})


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_template(**extra):
    fields = {
        "name": "Solicitud creada",
        "event_type": EventType.REQUEST_CREATED,
        "subject": "Recibimos tu solicitud",
        "body": "Hola {first_name}, tu solicitud {request_id} quedó pendiente.",
    }
    fields.update(extra)
    return NotificationTemplate.objects.create(**fields)


def valid_payload(**extra):
    payload = {
        "name": "Capacitación creada",
        "event_type": EventType.REQUEST_CREATED,
        "request_type": RequestType.TRAINING,
        "subject": "Tu solicitud de capacitación",
        "body": "Hola {first_name}, recibimos tu solicitud para el {desired_date}.",
    }
    payload.update(extra)
    return payload


@pytest.fixture(autouse=True)
def no_seeded_templates():
    """These tests manage the templates themselves; drop the ones notifications.0003 seeds."""
    NotificationTemplate.objects.all().delete()


@pytest.fixture
def admin():
    # The Administrador role gets system_config.manage_parameters from system_config.0002.
    user = make_user("admin@unicesar.edu.co", "9001", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=Role.objects.get(name=ADMIN_ROLE_NAME))
    return user


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


class TestTemplates:
    def test_create_and_list(self, admin_client):
        make_template()

        response = admin_client.post(LIST_URL, valid_payload(), format="json")

        assert response.status_code == 201
        body = response.json()
        assert body["event_type_display"] == "Solicitud creada"
        assert body["request_type_display"] == "Capacitación"
        assert len(admin_client.get(LIST_URL).json()["results"]) == 2

    def test_search_by_text_event_or_service(self, admin_client):
        make_template()
        make_template(
            name="Reserva aprobada",
            event_type=EventType.REQUEST_APPROVED,
            request_type=RequestType.SPACE_RESERVATION,
            subject="Tu reserva",
            body="Te esperamos en {space}.",
        )

        def names(term):
            response = admin_client.get(LIST_URL, {"search": term})
            return [template["name"] for template in response.json()["results"]]

        assert names("pendiente") == ["Solicitud creada"]  # body
        assert names("aprobada") == ["Reserva aprobada"]  # event label
        assert names("reserva de espacio") == ["Reserva aprobada"]  # service label
        assert len(names("")) == 2

    def test_generic_template_has_no_request_type(self, admin_client):
        response = admin_client.post(LIST_URL, valid_payload(request_type=""), format="json")

        assert response.status_code == 201
        assert response.json()["request_type"] == ""

    def test_edited_text_is_used_by_the_next_e_mail(self, admin_client, admin):
        """CA1: the saved text applies to the services."""
        template = make_template()

        admin_client.patch(detail_url(template.pk), {"subject": "Hola {first_name}"}, format="json")
        notify(EventType.REQUEST_CREATED, admin)

        assert Notification.objects.get().subject == "Hola Ana"

    def test_one_template_per_event_and_request_type(self, admin_client):
        make_template(request_type=RequestType.TRAINING)

        response = admin_client.post(LIST_URL, valid_payload(name="Otra"), format="json")

        assert response.status_code == 400
        assert response.json()["event_type"][0].startswith("Ya existe una plantilla para este")

    def test_editing_keeps_its_own_event(self, admin_client):
        template = make_template()

        response = admin_client.patch(detail_url(template.pk), {"body": "Nuevo texto"})

        assert response.status_code == 200

    @pytest.mark.parametrize(
        "text", ["Hola {first_name", "Hola first_name}", "Hola {}", "Hola {0}"]
    )
    def test_broken_placeholders_are_rejected(self, admin_client, text):
        response = admin_client.post(LIST_URL, valid_payload(body=text), format="json")

        assert response.status_code == 400
        assert response.json()["body"][0].startswith("Las variables se escriben entre llaves")

    def test_literal_braces_are_allowed(self, admin_client):
        response = admin_client.post(
            LIST_URL, valid_payload(body="Usa {{ y }} para llaves, {first_name}."), format="json"
        )

        assert response.status_code == 201

    def test_missing_and_invalid_fields(self, admin_client):
        missing = admin_client.post(LIST_URL, {}, format="json").json()
        invalid = admin_client.post(
            LIST_URL, valid_payload(event_type="X", request_type="Y"), format="json"
        ).json()

        assert missing["name"] == ["El nombre de la plantilla es obligatorio."]
        assert missing["event_type"] == ["El evento es obligatorio."]
        assert missing["subject"] == ["El asunto es obligatorio."]
        assert missing["body"] == ["El cuerpo del mensaje es obligatorio."]
        assert invalid["event_type"][0].startswith("Evento no válido")
        assert invalid["request_type"][0].startswith("Tipo de solicitud no válido")

    def test_delete(self, admin_client):
        template = make_template()

        assert admin_client.delete(detail_url(template.pk)).status_code == 204
        assert not NotificationTemplate.objects.exists()


class TestPermissions:
    def test_user_without_permission_is_rejected(self, api_client):
        template = make_template()
        student = client_for(make_user("ana@unicesar.edu.co", "1001"))

        assert student.get(LIST_URL).status_code == 403
        assert student.post(LIST_URL, valid_payload(), format="json").status_code == 403
        assert student.patch(detail_url(template.pk), {"body": "x"}).status_code == 403
        assert api_client.get(LIST_URL).status_code == 401
