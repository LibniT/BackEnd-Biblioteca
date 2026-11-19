"""HU-03 · CRUD de recursos académicos externos (bases de datos suscritas)."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Role, User, UserRole, UserType
from apps.core.rbac import ADMIN_ROLE_CODE
from apps.portal.models import AcademicResource, ResourceCategory

pytestmark = pytest.mark.django_db

LIST_URL = reverse("portal:resource-list")
MANAGE_LIST_URL = reverse("portal:manage-resource-list")
CATEGORIES_URL = reverse("portal:manage-resource-category-list")


def manage_url(pk):
    return reverse("portal:manage-resource-detail", kwargs={"pk": pk})


def category_url(pk):
    return reverse("portal:manage-resource-category-detail", kwargs={"pk": pk})


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_resource(category, name, **extra):
    extra.setdefault("url", f"https://{name.lower().replace(' ', '')}.example.com/")
    return AcademicResource.objects.create(category=category, name=name, **extra)


@pytest.fixture
def databases():
    return ResourceCategory.objects.create(name="Bases de datos", order=0)


@pytest.fixture
def journals():
    return ResourceCategory.objects.create(name="Revistas", order=1)


@pytest.fixture
def admin():
    # The Administrador role gets portal.manage_resources from migration portal.0004.
    user = make_user("admin@unicesar.edu.co", "9001", user_type=UserType.ADMINISTRATIVE)
    UserRole.objects.create(user=user, role=Role.objects.get(code=ADMIN_ROLE_CODE))
    return user


@pytest.fixture
def admin_client(admin):
    return client_for(admin)


@pytest.fixture
def student_client():
    return client_for(make_user("ana@unicesar.edu.co", "1001"))


def public_names(client):
    return [
        [r["name"] for r in category["resources"]]
        for category in client.get(LIST_URL).json()["categories"]
    ]


class TestPublicList:
    def test_active_resources_grouped_and_ordered(self, api_client, databases, journals):
        make_resource(journals, "Redalyc")
        make_resource(databases, "Scopus", order=2)
        make_resource(databases, "EBSCO", order=1)
        make_resource(databases, "Antigua", is_active=False)

        response = api_client.get(LIST_URL)

        assert response.status_code == 200
        body = response.json()
        assert body["message"] is None
        assert [c["name"] for c in body["categories"]] == ["Bases de datos", "Revistas"]
        assert public_names(api_client) == [["EBSCO", "Scopus"], ["Redalyc"]]

    def test_category_without_active_resources_is_hidden(self, api_client, databases, journals):
        make_resource(databases, "Scopus")
        make_resource(journals, "Antigua", is_active=False)

        assert [c["name"] for c in api_client.get(LIST_URL).json()["categories"]] == [
            "Bases de datos"
        ]

    def test_empty_list_has_a_message(self, api_client):
        body = api_client.get(LIST_URL).json()

        assert body["categories"] == []
        assert body["message"].startswith("En este momento no hay recursos académicos")

    def test_fields_of_each_resource(self, api_client, databases):
        resource = make_resource(databases, "Scopus", description="Citas y resúmenes")

        item = api_client.get(LIST_URL).json()["categories"][0]["resources"][0]

        assert item == {
            "id": resource.pk,
            "name": "Scopus",
            "description": "Citas y resúmenes",
            "url": "https://scopus.example.com/",
            "requires_authentication": False,
        }


class TestAuthenticationRequired:
    def test_anonymous_does_not_get_the_link(self, api_client, databases):
        make_resource(databases, "Scopus", requires_authentication=True)
        make_resource(databases, "Redalyc")

        resources = api_client.get(LIST_URL).json()["categories"][0]["resources"]

        by_name = {r["name"]: r for r in resources}
        assert by_name["Scopus"]["url"] is None
        assert by_name["Scopus"]["requires_authentication"] is True
        assert by_name["Redalyc"]["url"] == "https://redalyc.example.com/"

    def test_logged_in_user_gets_the_link(self, student_client, databases):
        make_resource(databases, "Scopus", requires_authentication=True)

        resource = student_client.get(LIST_URL).json()["categories"][0]["resources"][0]

        assert resource["url"] == "https://scopus.example.com/"


class TestManageResources:
    def test_create(self, admin_client, databases, api_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            {
                "category": databases.pk,
                "name": "Scopus",
                "url": "https://www.scopus.com/",
                "requires_authentication": True,
            },
            format="json",
        )

        assert response.status_code == 201
        body = response.json()
        assert body["category_name"] == "Bases de datos"
        assert body["is_active"] is True
        assert public_names(api_client) == [["Scopus"]]

    def test_list_includes_inactive_and_filters(self, admin_client, databases, journals):
        make_resource(databases, "Scopus")
        make_resource(databases, "Antigua", is_active=False)
        make_resource(journals, "Redalyc")

        def names(**params):
            return {r["name"] for r in admin_client.get(MANAGE_LIST_URL, params).json()["results"]}

        assert names() == {"Scopus", "Antigua", "Redalyc"}
        assert names(category=databases.pk) == {"Scopus", "Antigua"}
        assert names(is_active="false") == {"Antigua"}

    @pytest.mark.parametrize("params", [{"category": "abc"}, {"is_active": "si"}])
    def test_invalid_filters(self, admin_client, params):
        assert admin_client.get(MANAGE_LIST_URL, params).status_code == 400

    def test_edit_and_move_to_another_category(self, admin_client, databases, journals):
        resource = make_resource(databases, "Redalyc")

        response = admin_client.patch(
            manage_url(resource.pk),
            {"category": journals.pk, "url": "https://www.redalyc.org/"},
            format="json",
        )

        assert response.status_code == 200
        resource.refresh_from_db()
        assert resource.category == journals
        assert resource.url == "https://www.redalyc.org/"

    def test_deactivate_hides_it_from_the_portal(self, admin_client, databases, api_client):
        resource = make_resource(databases, "Scopus")

        admin_client.patch(manage_url(resource.pk), {"is_active": False}, format="json")

        assert api_client.get(LIST_URL).json()["categories"] == []
        assert AcademicResource.objects.filter(pk=resource.pk).exists()

    def test_delete(self, admin_client, databases):
        resource = make_resource(databases, "Scopus")

        assert admin_client.delete(manage_url(resource.pk)).status_code == 204
        assert not AcademicResource.objects.exists()

    def test_missing_fields_are_reported_in_spanish(self, admin_client):
        errors = admin_client.post(MANAGE_LIST_URL, {}, format="json").json()

        assert errors["category"] == ["La categoría es obligatoria."]
        assert errors["name"] == ["El nombre del recurso es obligatorio."]
        assert errors["url"] == ["El enlace del recurso es obligatorio."]

    @pytest.mark.parametrize("url", ["scopus.com", "ftp://archivos.example.com/", "javascript:x"])
    def test_link_must_be_http_or_https(self, admin_client, databases, url):
        response = admin_client.post(
            MANAGE_LIST_URL, {"category": databases.pk, "name": "X", "url": url}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["url"] == [
            "El enlace no es válido. Debe empezar por http:// o https://."
        ]

    def test_unknown_category(self, admin_client):
        response = admin_client.post(
            MANAGE_LIST_URL,
            {"category": 999999, "name": "X", "url": "https://x.example.com/"},
            format="json",
        )

        assert response.status_code == 400
        assert response.json()["category"] == ["La categoría no existe."]

    def test_name_is_unique_within_the_category(self, admin_client, databases, journals):
        make_resource(databases, "Scopus")

        same_category = admin_client.post(
            MANAGE_LIST_URL,
            {"category": databases.pk, "name": "scopus", "url": "https://x.example.com/"},
            format="json",
        )
        other_category = admin_client.post(
            MANAGE_LIST_URL,
            {"category": journals.pk, "name": "Scopus", "url": "https://x.example.com/"},
            format="json",
        )

        assert same_category.status_code == 400
        assert same_category.json()["name"] == [
            "Ya existe un recurso con este nombre en la categoría."
        ]
        assert other_category.status_code == 201

    def test_editing_keeps_its_own_name(self, admin_client, databases):
        resource = make_resource(databases, "Scopus")

        response = admin_client.put(
            manage_url(resource.pk),
            {"category": databases.pk, "name": "Scopus", "url": "https://www.scopus.com/"},
            format="json",
        )

        assert response.status_code == 200


class TestManageCategories:
    def test_create_list_and_edit(self, admin_client):
        response = admin_client.post(
            CATEGORIES_URL, {"name": "Bases de datos", "order": 1}, format="json"
        )
        assert response.status_code == 201
        pk = response.json()["id"]

        admin_client.post(CATEGORIES_URL, {"name": "Repositorios", "order": 0}, format="json")
        names = [c["name"] for c in admin_client.get(CATEGORIES_URL).json()["results"]]
        assert names == ["Repositorios", "Bases de datos"]

        response = admin_client.patch(category_url(pk), {"description": "Suscritas"})
        assert response.status_code == 200
        assert ResourceCategory.objects.get(pk=pk).description == "Suscritas"

    def test_duplicated_or_missing_name(self, admin_client, databases):
        duplicated = admin_client.post(CATEGORIES_URL, {"name": "Bases de datos"}, format="json")
        missing = admin_client.post(CATEGORIES_URL, {}, format="json")

        assert duplicated.json()["name"] == ["Ya existe una categoría con este nombre."]
        assert missing.json()["name"] == ["El nombre de la categoría es obligatorio."]

    def test_empty_category_can_be_deleted(self, admin_client, databases):
        assert admin_client.delete(category_url(databases.pk)).status_code == 204

    def test_category_with_resources_cannot_be_deleted(self, admin_client, databases):
        make_resource(databases, "Scopus")

        response = admin_client.delete(category_url(databases.pk))

        assert response.status_code == 400
        assert response.json()["detail"][0].startswith("No se puede eliminar la categoría")
        assert ResourceCategory.objects.filter(pk=databases.pk).exists()


class TestPermissions:
    @pytest.mark.parametrize(
        ("method", "url"),
        [
            ("get", MANAGE_LIST_URL),
            ("post", MANAGE_LIST_URL),
            ("get", CATEGORIES_URL),
            ("post", CATEGORIES_URL),
        ],
    )
    def test_user_without_permission_is_rejected(self, student_client, method, url):
        response = getattr(student_client, method)(url, {}, format="json")

        assert response.status_code == 403
        assert response.json()["detail"] == "No tienes permiso para realizar esta acción."

    def test_user_without_permission_cannot_edit_or_delete(self, student_client, databases):
        resource = make_resource(databases, "Scopus")

        assert student_client.patch(manage_url(resource.pk), {"name": "x"}).status_code == 403
        assert student_client.delete(manage_url(resource.pk)).status_code == 403
        assert student_client.delete(category_url(databases.pk)).status_code == 403
        assert AcademicResource.objects.filter(name="Scopus").exists()

    def test_anonymous_cannot_manage(self, api_client):
        assert api_client.get(MANAGE_LIST_URL).status_code == 401

    def test_public_list_needs_no_session(self, api_client):
        assert api_client.get(LIST_URL).status_code == 200

    def test_administrator_role_has_the_permission(self, admin):
        assert admin.has_perm("portal.manage_resources")
