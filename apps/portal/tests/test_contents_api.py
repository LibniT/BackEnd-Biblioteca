"""HU-04 · API CRUD y ordenamiento de los contenidos del portal."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Role, User, UserRole, UserType
from apps.core.rbac import ADMIN_ROLE_CODE
from apps.portal.models import Content, ContentKind, ContentStatus

pytestmark = pytest.mark.django_db

LIST_URL = reverse("portal:content-list")
MANAGE_LIST_URL = reverse("portal:manage-content-list")
REORDER_URL = reverse("portal:manage-content-reorder")


@pytest.fixture(autouse=True)
def _no_seeded_contents():
    # portal.0005 seeds the self-archiving guide (HU-11); these tests count every content.
    Content.objects.all().delete()


def detail_url(slug):
    return reverse("portal:content-detail", kwargs={"slug": slug})


def manage_url(slug):
    return reverse("portal:manage-content-detail", kwargs={"slug": slug})


def publish_url(slug):
    return reverse("portal:manage-content-publish", kwargs={"slug": slug})


def hide_url(slug):
    return reverse("portal:manage-content-hide", kwargs={"slug": slug})


def make_content(title, **extra):
    fields = {
        "slug": title.lower().replace(" ", "-"),
        "content_type": ContentKind.NOTICE,
        "body": f"Contenido de {title}",
        "status": ContentStatus.PUBLISHED,
        "published_at": timezone.now(),
    }
    fields.update(extra)
    return Content.objects.create(title=title, **fields)


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def public_slugs(api_client, **params):
    return [c["slug"] for c in api_client.get(LIST_URL, params).json()["results"]]


@pytest.fixture
def admin():
    # The Administrador role gets portal.manage_content from migration portal.0003.
    user = make_user("admin@unicesar.edu.co", "9001", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=Role.objects.get(code=ADMIN_ROLE_CODE))
    return user


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


def valid_payload(**extra):
    payload = {
        "content_type": ContentKind.NEWS,
        "title": "Nueva sala de lectura",
        "slug": "nueva-sala-de-lectura",
        "body": "La biblioteca abre una nueva sala de lectura.",
    }
    payload.update(extra)
    return payload


class TestPublicContents:
    def test_lists_only_published_in_order(self, api_client):
        now = timezone.now()
        make_content("Segundo", order=2)
        make_content("Primero reciente", order=1, published_at=now)
        make_content("Primero antiguo", order=1, published_at=now - timedelta(days=3))
        make_content("Borrador", status=ContentStatus.DRAFT, published_at=None)
        make_content("Oculto", status=ContentStatus.HIDDEN)

        response = api_client.get(LIST_URL)

        assert response.status_code == 200
        assert [c["slug"] for c in response.json()["results"]] == [
            "primero-reciente",
            "primero-antiguo",
            "segundo",
        ]

    def test_scheduled_content_waits_for_its_date(self, api_client):
        make_content("Programado", published_at=timezone.now() + timedelta(days=1))
        make_content("Hace un minuto", published_at=timezone.now() - timedelta(minutes=1))
        make_content("Sin fecha", published_at=None)

        assert sorted(public_slugs(api_client)) == ["hace-un-minuto", "sin-fecha"]
        assert api_client.get(detail_url("programado")).status_code == 404

    def test_does_not_expose_management_fields(self, api_client):
        make_content("Aviso")

        item = api_client.get(LIST_URL).json()["results"][0]

        assert set(item) == {
            "content_type",
            "content_type_display",
            "title",
            "slug",
            "body",
            "published_at",
        }
        assert item["content_type_display"] == "Aviso"

    def test_filters_by_content_type(self, api_client):
        make_content("Aviso")
        make_content("Noticia", content_type=ContentKind.NEWS)
        make_content("Guia", content_type=ContentKind.PAGE)

        assert public_slugs(api_client, content_type="NEWS") == ["noticia"]

    def test_invalid_content_type_is_rejected(self, api_client):
        response = api_client.get(LIST_URL, {"content_type": "BLOG"})

        assert response.status_code == 400
        assert "Tipo de contenido no válido" in response.json()["content_type"][0]

    def test_detail_of_published_content(self, api_client):
        make_content("Horario de vacaciones")

        response = api_client.get(detail_url("horario-de-vacaciones"))

        assert response.status_code == 200
        assert response.json()["title"] == "Horario de vacaciones"

    @pytest.mark.parametrize("status", [ContentStatus.DRAFT, ContentStatus.HIDDEN])
    def test_detail_of_unpublished_content_is_404(self, api_client, status):
        make_content("Privado", status=status)
        assert api_client.get(detail_url("privado")).status_code == 404

    def test_detail_of_missing_content_is_404(self, api_client):
        assert api_client.get(detail_url("no-existe")).status_code == 404


class TestCA1CreateAndEdit:
    def test_create_as_draft_is_not_visible(self, admin_client, admin, api_client):
        response = admin_client.post(MANAGE_LIST_URL, valid_payload(), format="json")

        assert response.status_code == 201
        body = response.json()
        assert body["status"] == ContentStatus.DRAFT
        assert body["published_at"] is None
        content = Content.objects.get(slug="nueva-sala-de-lectura")
        assert content.created_by == admin
        assert content.updated_by == admin
        assert public_slugs(api_client) == []

    def test_create_as_published_is_visible(self, admin_client, api_client):
        response = admin_client.post(
            MANAGE_LIST_URL, valid_payload(status=ContentStatus.PUBLISHED), format="json"
        )

        assert response.status_code == 201
        assert response.json()["published_at"] is not None
        assert public_slugs(api_client) == ["nueva-sala-de-lectura"]

    def test_edit_updates_content_and_audit(self, admin_client, admin):
        content = make_content("Aviso viejo", status=ContentStatus.DRAFT, published_at=None)

        response = admin_client.patch(
            manage_url(content.slug),
            {"title": "Aviso actualizado", "status": ContentStatus.PUBLISHED},
            format="json",
        )

        assert response.status_code == 200
        content.refresh_from_db()
        assert content.title == "Aviso actualizado"
        assert content.status == ContentStatus.PUBLISHED
        assert content.published_at is not None
        assert content.updated_by == admin
        assert content.created_by is None

    def test_full_update_with_put(self, admin_client):
        content = make_content("Aviso")

        response = admin_client.put(
            manage_url(content.slug), valid_payload(slug="aviso", order=5), format="json"
        )

        assert response.status_code == 200
        content.refresh_from_db()
        assert content.content_type == ContentKind.NEWS
        assert content.order == 5

    def test_manage_list_includes_every_status(self, admin_client):
        make_content("Publicado")
        make_content("Borrador", status=ContentStatus.DRAFT, published_at=None)
        make_content("Oculto", status=ContentStatus.HIDDEN)

        results = admin_client.get(MANAGE_LIST_URL).json()["results"]

        assert {c["slug"] for c in results} == {"publicado", "borrador", "oculto"}

    def test_delete(self, admin_client):
        content = make_content("Aviso")

        assert admin_client.delete(manage_url(content.slug)).status_code == 204
        assert not Content.objects.filter(pk=content.pk).exists()

    def test_publish_sets_date_once(self, admin_client, admin, api_client):
        content = make_content("Aviso", status=ContentStatus.DRAFT, published_at=None)

        response = admin_client.post(publish_url(content.slug))

        assert response.status_code == 200
        content.refresh_from_db()
        first_date = content.published_at
        assert content.status == ContentStatus.PUBLISHED
        assert first_date is not None
        assert content.updated_by == admin
        assert public_slugs(api_client) == ["aviso"]

        admin_client.post(publish_url(content.slug))
        content.refresh_from_db()
        assert content.published_at == first_date


class TestCA2Hide:
    def test_hidden_content_is_no_longer_visible(self, admin_client, admin, api_client):
        content = make_content("Aviso")
        assert public_slugs(api_client) == ["aviso"]

        response = admin_client.post(hide_url(content.slug))

        assert response.status_code == 200
        assert response.json()["status"] == ContentStatus.HIDDEN
        content.refresh_from_db()
        assert content.updated_by == admin
        assert public_slugs(api_client) == []
        assert api_client.get(detail_url("aviso")).status_code == 404

    def test_publishing_again_shows_it(self, admin_client, api_client):
        content = make_content("Aviso", status=ContentStatus.HIDDEN)

        admin_client.post(publish_url(content.slug))

        assert public_slugs(api_client) == ["aviso"]

    def test_unknown_slug_is_404(self, admin_client):
        assert admin_client.post(hide_url("no-existe")).status_code == 404


class TestCA3Validation:
    def test_missing_fields_are_reported_in_spanish(self, admin_client):
        response = admin_client.post(MANAGE_LIST_URL, {}, format="json")

        assert response.status_code == 400
        errors = response.json()
        assert errors["title"] == ["El título es obligatorio."]
        assert errors["slug"] == ["El slug es obligatorio."]
        assert errors["body"] == ["El contenido es obligatorio."]
        assert errors["content_type"] == ["El tipo de contenido es obligatorio."]
        assert not Content.objects.exists()

    def test_blank_fields_are_rejected(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL, valid_payload(title="  ", body=""), format="json"
        )

        assert response.status_code == 400
        assert response.json()["title"] == ["El título no puede estar vacío."]
        assert response.json()["body"] == ["El contenido no puede estar vacío."]

    def test_duplicated_slug_is_rejected(self, admin_client):
        make_content("Aviso", slug="nueva-sala-de-lectura")

        response = admin_client.post(MANAGE_LIST_URL, valid_payload(), format="json")

        assert response.status_code == 400
        assert response.json()["slug"] == ["Ya existe un contenido con este slug."]

    def test_invalid_choices_are_rejected(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            valid_payload(content_type="BLOG", status="ARCHIVED"),
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["content_type"][0].startswith("Tipo de contenido no válido")
        assert response.json()["status"][0].startswith("Estado no válido")

    def test_invalid_slug_order_and_length(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            valid_payload(title="x" * 201, slug="con espacios", order=-1),
            format="json",
        )

        assert response.status_code == 400
        errors = response.json()
        assert errors["title"] == ["El título no puede superar 200 caracteres."]
        assert errors["slug"][0].startswith("El slug solo puede contener")
        assert errors["order"] == ["El orden no puede ser negativo."]

    def test_invalid_edit_keeps_the_content(self, admin_client):
        content = make_content("Aviso")

        response = admin_client.patch(manage_url(content.slug), {"title": ""}, format="json")

        assert response.status_code == 400
        content.refresh_from_db()
        assert content.title == "Aviso"


class TestCA4Reorder:
    def test_reorder_changes_public_order(self, admin_client, admin, api_client):
        first = make_content("Primero", order=0)
        second = make_content("Segundo", order=1)
        third = make_content("Tercero", order=2)

        response = admin_client.post(
            REORDER_URL,
            {
                "items": [
                    {"id": first.pk, "order": 2},
                    {"id": second.pk, "order": 0},
                    {"id": third.pk, "order": 1},
                ]
            },
            format="json",
        )

        assert response.status_code == 200
        assert [c["slug"] for c in response.json()] == ["segundo", "tercero", "primero"]
        assert public_slugs(api_client) == ["segundo", "tercero", "primero"]
        first.refresh_from_db()
        assert first.updated_by == admin

    def test_duplicated_ids_are_rejected(self, admin_client):
        content = make_content("Aviso", order=3)

        response = admin_client.post(
            REORDER_URL,
            {"items": [{"id": content.pk, "order": 0}, {"id": content.pk, "order": 1}]},
            format="json",
        )

        assert response.status_code == 400
        assert "repetidos" in response.json()["items"][0]
        content.refresh_from_db()
        assert content.order == 3

    def test_missing_ids_change_nothing(self, admin_client):
        content = make_content("Aviso", order=3)

        response = admin_client.post(
            REORDER_URL,
            {"items": [{"id": content.pk, "order": 0}, {"id": 999999, "order": 1}]},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["items"] == ["No existen contenidos con id: 999999."]
        content.refresh_from_db()
        assert content.order == 3

    @pytest.mark.parametrize(
        "payload",
        [{}, {"items": []}, {"items": [{"id": 1, "order": -1}]}, {"items": "x"}],
    )
    def test_invalid_payload_is_rejected(self, admin_client, payload):
        response = admin_client.post(REORDER_URL, payload, format="json")
        assert response.status_code == 400


class TestPermissions:
    @pytest.mark.parametrize(
        ("method", "url"),
        [
            ("get", MANAGE_LIST_URL),
            ("post", MANAGE_LIST_URL),
            ("post", REORDER_URL),
        ],
    )
    def test_user_without_permission_is_rejected(self, method, url):
        student = make_user("ana@unicesar.edu.co", "1001")

        response = getattr(client_for(student), method)(url, {}, format="json")

        assert response.status_code == 403
        assert response.json()["detail"] == "No tienes permiso para realizar esta acción."

    def test_user_without_permission_cannot_edit_publish_or_hide(self):
        content = make_content("Aviso", status=ContentStatus.DRAFT, published_at=None)
        client = client_for(make_user("ana@unicesar.edu.co", "1001"))

        assert client.patch(manage_url(content.slug), {"title": "x"}).status_code == 403
        assert client.delete(manage_url(content.slug)).status_code == 403
        assert client.post(publish_url(content.slug)).status_code == 403
        assert client.post(hide_url(content.slug)).status_code == 403
        content.refresh_from_db()
        assert content.status == ContentStatus.DRAFT

    def test_anonymous_cannot_manage(self, api_client):
        assert api_client.get(MANAGE_LIST_URL).status_code == 401

    def test_public_endpoints_need_no_session(self, api_client):
        make_content("Aviso")
        assert api_client.get(LIST_URL).status_code == 200
        assert api_client.get(detail_url("aviso")).status_code == 200

    def test_administrator_role_has_the_permission(self, admin):
        assert admin.has_perm("portal.manage_content")
