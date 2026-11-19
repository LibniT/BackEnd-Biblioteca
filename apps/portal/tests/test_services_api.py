"""HU-01 · Endpoints públicos del Portal y Presentación de Servicios."""

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.portal.models import Service, ServiceCategory
from apps.portal.views import NO_SERVICES_MESSAGE

LIST_URL = reverse("portal:service-list")


def detail_url(slug):
    return reverse("portal:service-detail", kwargs={"slug": slug})


def make_category(name, order=0):
    return ServiceCategory.objects.create(name=name, slug=name.lower(), order=order)


def make_service(category, name, **extra):
    fields = {
        "slug": name.lower().replace(" ", "-"),
        "summary": f"Resumen de {name}",
        "description": f"Descripción de {name}",
        "target_audience": "Estudiantes",
        "request_method": "En línea",
        "schedule": "Lunes a viernes",
    }
    fields.update(extra)
    return Service.objects.create(category=category, name=name, **fields)


@pytest.mark.django_db
class TestServiceList:
    def test_ca1_lists_published_services_grouped_and_ordered(self, api_client):
        spaces = make_category("Espacios", order=2)
        loans = make_category("Prestamos", order=1)
        make_service(spaces, "Hemeroteca", order=2)
        make_service(spaces, "Sala de Juntas", order=1)
        make_service(loans, "Virtualteca")

        response = api_client.get(LIST_URL)

        assert response.status_code == 200
        body = response.json()
        assert body["message"] is None
        assert [c["name"] for c in body["categories"]] == ["Prestamos", "Espacios"]
        assert [s["name"] for s in body["categories"][1]["services"]] == [
            "Sala de Juntas",
            "Hemeroteca",
        ]

    def test_is_public(self, api_client):
        make_service(make_category("Espacios"), "Hemeroteca")
        assert api_client.get(LIST_URL).status_code == 200

    def test_ca3_inactive_service_is_listed_as_unavailable(self, api_client):
        cat = make_category("Espacios")
        make_service(cat, "Sala de Juntas", is_active=False)

        services = api_client.get(LIST_URL).json()["categories"][0]["services"]

        assert services[0]["slug"] == "sala-de-juntas"
        assert services[0]["is_available"] is False

    def test_ca3_unpublished_service_is_hidden(self, api_client):
        cat = make_category("Espacios")
        make_service(cat, "Sala de Juntas")
        make_service(cat, "Hemeroteca", is_published=False)

        services = api_client.get(LIST_URL).json()["categories"][0]["services"]

        assert [s["name"] for s in services] == ["Sala de Juntas"]

    def test_category_without_published_services_is_hidden(self, api_client):
        make_service(make_category("Espacios"), "Hemeroteca", is_published=False)
        make_service(make_category("Prestamos"), "Virtualteca")

        categories = api_client.get(LIST_URL).json()["categories"]

        assert [c["name"] for c in categories] == ["Prestamos"]

    def test_no_published_services_returns_informative_message(self, api_client):
        make_service(make_category("Espacios"), "Hemeroteca", is_published=False)

        body = api_client.get(LIST_URL).json()

        assert body == {"message": NO_SERVICES_MESSAGE, "categories": []}

    def test_exposes_requires_authentication_flag(self, api_client):
        make_service(make_category("Espacios"), "Sala de Juntas", requires_authentication=True)

        service = api_client.get(LIST_URL).json()["categories"][0]["services"][0]

        assert service["requires_authentication"] is True


@pytest.mark.django_db
class TestServiceDetail:
    def test_ca2_returns_description_audience_request_method_and_schedule(self, api_client):
        service = make_service(
            make_category("Espacios"),
            "Sala de Juntas",
            description="Sala para reuniones",
            target_audience="Docentes",
            request_method="Reserva en línea",
            schedule="7am a 6pm",
        )

        response = api_client.get(detail_url(service.slug))

        assert response.status_code == 200
        body = response.json()
        assert body["description"] == "Sala para reuniones"
        assert body["target_audience"] == "Docentes"
        assert body["request_method"] == "Reserva en línea"
        assert body["schedule"] == "7am a 6pm"
        assert body["category"] == {"name": "Espacios", "slug": "espacios"}

    def test_ca3_inactive_service_detail_is_marked_unavailable(self, api_client):
        service = make_service(make_category("Espacios"), "Sala de Juntas", is_active=False)

        body = api_client.get(detail_url(service.slug)).json()

        assert body["is_available"] is False

    def test_unpublished_service_returns_404(self, api_client):
        service = make_service(make_category("Espacios"), "Hemeroteca", is_published=False)

        assert api_client.get(detail_url(service.slug)).status_code == 404

    def test_unknown_slug_returns_404(self, api_client):
        assert api_client.get(detail_url("no-existe")).status_code == 404


@pytest.mark.django_db
def test_initial_fixture_loads_the_real_services(api_client):
    call_command("loaddata", "portal_services", verbosity=0)

    categories = api_client.get(LIST_URL).json()["categories"]
    names = {s["name"] for c in categories for s in c["services"]}

    assert names == {
        "Préstamo Virtualteca",
        "Sala de Juntas",
        "Hemeroteca",
        "Repositorio Institucional",
        "Asesorías",
        "Capacitaciones",
    }
    training = next(s for c in categories if c["slug"] == "capacitaciones" for s in c["services"])
    assert training["access_url"] == "/capacitaciones"
