"""2.1.0, fase 3 · Servicios del portal, calificar la capacitación, tablet por código, correo
institucional y página de condiciones de las tablets."""

import pytest
from django.core import mail
from django.urls import reverse

from apps.core.models import RequestStatus
from apps.notifications.models import EventType
from apps.notifications.services import notify
from apps.portal.models import Content, Service, ServiceCategory
from apps.system_config.models import GeneralParameter
from apps.tablets.models import Tablet
from apps.trainings.models import TrainingRequest
from apps.trainings.tests.conftest import client_for, make_training, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client():
    return client_for(make_user("admin@unicesar.edu.co", role="administrador"))


class TestServices:
    @pytest.fixture
    def category(self):
        return ServiceCategory.objects.create(name="Préstamos", slug="prestamos")

    def payload(self, category, **changes):
        return {
            "category": category.pk,
            "name": "Préstamo de tablets",
            "slug": "prestamo-tablets",
            "summary": "Tablets por horas",
            "description": "Préstamo dentro de la biblioteca.",
            "target_audience": "Comunidad UPC",
            "request_method": "Desde la app",
            "schedule": "Lunes a viernes",
            **changes,
        }

    def test_create_deactivate_and_unpublish(self, admin_client, api_client, category):
        created = admin_client.post(
            reverse("portal:manage-service-list"), self.payload(category), format="json"
        )
        assert created.status_code == 201, created.json()
        assert created.json()["category_name"] == "Préstamos"
        url = reverse("portal:manage-service-detail", args=["prestamo-tablets"])

        admin_client.patch(url, {"is_active": False}, format="json")
        detail = api_client.get(reverse("portal:service-detail", args=["prestamo-tablets"]))
        assert detail.json()["is_available"] is False

        admin_client.patch(url, {"is_published": False}, format="json")
        assert (
            api_client.get(reverse("portal:service-detail", args=["prestamo-tablets"])).status_code
            == 404
        )

    def test_the_slug_is_unique(self, admin_client, category):
        url = reverse("portal:manage-service-list")
        admin_client.post(url, self.payload(category), format="json")
        again = admin_client.post(url, self.payload(category, name="Otro"), format="json")
        assert again.status_code == 400
        assert Service.objects.count() == 1

    def test_categories_for_the_form(self, admin_client, category):
        rows = admin_client.get(reverse("portal:manage-service-category-list")).json()
        assert [row["slug"] for row in rows] == ["prestamos"]

    def test_the_community_cannot_manage(self):
        student = make_user("ana@unicesar.edu.co")
        assert client_for(student).get(reverse("portal:manage-service-list")).status_code == 403


class TestRateTraining:
    def url(self, training):
        return reverse("trainings:request-rate", args=[training.service_request_id])

    def test_once_when_it_finished(self):
        student = make_user("ana@unicesar.edu.co")
        training = make_training(student, status=RequestStatus.COMPLETED)
        client = client_for(student)

        response = client.post(
            self.url(training), {"quality_rating": 4, "comment": "Útil"}, format="json"
        )

        assert response.status_code == 200, response.json()
        assert (response.json()["quality_rating"], response.json()["quality_comment"]) == (
            4,
            "Útil",
        )
        again = client.post(self.url(training), {"quality_rating": 5}, format="json")
        assert again.status_code == 400
        assert TrainingRequest.objects.get(pk=training.pk).quality_rating == 4

    def test_not_before_it_finished(self):
        student = make_user("ana@unicesar.edu.co")
        training = make_training(student, status=RequestStatus.APPROVED)
        response = client_for(student).post(
            self.url(training), {"quality_rating": 4}, format="json"
        )
        assert response.status_code == 409

    def test_only_the_requester(self):
        training = make_training(make_user("ana@unicesar.edu.co"), status=RequestStatus.COMPLETED)
        other = make_user("otro@unicesar.edu.co")
        response = client_for(other).post(self.url(training), {"quality_rating": 4}, format="json")
        assert response.status_code == 404


def test_tablet_by_code_or_serial(admin_client):
    Tablet.objects.create(internal_code="TB-001", serial="SN-AAA", model="Tab A8")
    Tablet.objects.create(internal_code="TB-002", serial="SN-BBB", model="Tab A8")
    url = reverse("tablets:manage-tablet-list")

    for term in ("tb-001", "aaa"):
        rows = admin_client.get(url, {"search": term}).json()["results"]
        assert [row["internal_code"] for row in rows] == ["TB-001"], term


def test_the_email_uses_the_institutional_parameters(django_capture_on_commit_callbacks, settings):
    settings.DEFAULT_FROM_EMAIL = "Biblioteca <no-reply@unicesar.edu.co>"
    GeneralParameter.objects.create(code="email-reply-to", value="biblioteca@unicesar.edu.co")
    GeneralParameter.objects.filter(code="email-signature").update(value="Sede Sabanas")
    user = make_user("ana@unicesar.edu.co")

    with django_capture_on_commit_callbacks(execute=True):
        notify(EventType.REQUEST_CREATED, user)

    message = mail.outbox[0]
    assert message.from_email == "Biblioteca UPC <no-reply@unicesar.edu.co>"
    assert message.reply_to == ["biblioteca@unicesar.edu.co"]
    assert message.body.endswith("--\nSede Sabanas")


def test_the_tablet_conditions_page_starts_as_a_draft(api_client):
    page = Content.objects.get(slug="condiciones-tablets")
    assert page.status == "DRAFT"
    url = reverse("portal:content-detail", args=["condiciones-tablets"])
    assert api_client.get(url).status_code == 404
