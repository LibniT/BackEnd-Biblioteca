"""HU-29 · Guías de la biblioteca (con PDF) y #290 · Fotos del carrusel de Inicio."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from apps.core.models import User
from apps.portal.models import Guide, HomePhoto
from apps.trainings.tests.conftest import client_for, make_user

pytestmark = pytest.mark.django_db

GUIDES_URL = reverse("portal:guide-list")
MANAGE_GUIDES_URL = reverse("portal:manage-guide-list")
PHOTOS_URL = reverse("portal:home-photo-list")
MANAGE_PHOTOS_URL = reverse("portal:manage-home-photo-list")


def pdf(name="guia.pdf", content=b"%PDF-1.4\n%%EOF\n"):
    return SimpleUploadedFile(name, content, content_type="application/pdf")


def image(name="foto.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "teal").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


@pytest.fixture(autouse=True)
def media_in_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def admin_client():
    return client_for(make_user("admin@unicesar.edu.co", role="administrador"))


class TestGuides:
    def test_a_pdf_guide_is_published_and_read_without_login(self, admin_client, api_client):
        created = admin_client.post(
            MANAGE_GUIDES_URL,
            {"title": "Normas APA", "file": pdf("apa.pdf"), "is_published": True},
            format="multipart",
        )

        assert created.status_code == 201, created.json()
        listed = api_client.get(GUIDES_URL).json()["results"]
        assert [guide["title"] for guide in listed] == ["Normas APA"]
        file = listed[0]["file"]
        assert (file["name"], file["size"]) == ("apa.pdf", 15)
        assert Guide.objects.get().file_size == 15  # stored, not asked to the bucket
        assert file["url"].startswith("http://testserver/media/guides/")
        assert "T" in listed[0]["updated_at"]  # date and time

    def test_a_draft_is_not_public(self, admin_client, api_client):
        admin_client.post(MANAGE_GUIDES_URL, {"title": "Borrador", "body": "Texto"}, format="json")
        assert api_client.get(GUIDES_URL).json()["results"] == []

    def test_it_needs_text_a_link_or_a_pdf(self, admin_client):
        response = admin_client.post(MANAGE_GUIDES_URL, {"title": "Vacía"}, format="json")
        assert response.status_code == 400

    def test_only_a_pdf(self, admin_client):
        response = admin_client.post(
            MANAGE_GUIDES_URL,
            {"title": "Falsa", "file": pdf("x.pdf", b"not a pdf")},
            format="multipart",
        )
        assert response.status_code == 400
        assert response.json() == {"file": ["El archivo debe ser un PDF."]}

    def test_a_link_guide_becomes_a_written_one(self, admin_client):
        guide_id = admin_client.post(
            MANAGE_GUIDES_URL,
            {"title": "Scopus", "link": "https://drive.google.com/x"},
            format="json",
        ).json()["id"]
        url = reverse("portal:manage-guide-detail", args=[guide_id])

        response = admin_client.patch(url, {"link": None, "body": "Paso a paso"}, format="json")

        assert response.status_code == 200, response.json()
        assert (response.json()["link"], response.json()["body"]) == ("", "Paso a paso")

    def test_removing_the_pdf_deletes_the_file(self, admin_client, tmp_path):
        guide_id = admin_client.post(
            MANAGE_GUIDES_URL, {"title": "APA", "body": "x", "file": pdf()}, format="multipart"
        ).json()["id"]
        name = Guide.objects.get(pk=guide_id).file.name

        admin_client.patch(
            reverse("portal:manage-guide-detail", args=[guide_id]), {"file": None}, format="json"
        )

        assert not (tmp_path / name).exists()
        assert not Guide.objects.get(pk=guide_id).file

    def test_the_community_cannot_manage(self, api_client):
        student = make_user("ana@unicesar.edu.co")
        assert client_for(student).get(MANAGE_GUIDES_URL).status_code == 403


class TestHomePhotos:
    def publish(self, client, description="Sala", **extra):
        return client.post(
            MANAGE_PHOTOS_URL,
            {"image": image(), "description": description, "is_published": True, **extra},
            format="multipart",
        )

    def test_at_most_five_published(self, admin_client, api_client):
        for number in range(5):
            assert self.publish(admin_client, f"Foto {number}", order=5 - number).status_code == 201

        sixth = self.publish(admin_client, "Sexta")

        assert sixth.status_code == 400
        assert "is_published" in sixth.json()
        public = api_client.get(PHOTOS_URL).json()
        assert [photo["description"] for photo in public] == [f"Foto {n}" for n in range(4, -1, -1)]

    def test_a_hidden_one_can_wait(self, admin_client):
        for number in range(5):
            self.publish(admin_client, f"Foto {number}")
        hidden = admin_client.post(
            MANAGE_PHOTOS_URL, {"image": image(), "description": "Después"}, format="multipart"
        )
        assert hidden.status_code == 201
        assert HomePhoto.objects.filter(is_published=True).count() == 5

    def test_publishing_by_editing_also_respects_the_limit(self, admin_client):
        for number in range(5):
            self.publish(admin_client, f"Foto {number}")
        hidden = admin_client.post(
            MANAGE_PHOTOS_URL, {"image": image(), "description": "Oculta"}, format="multipart"
        ).json()["id"]

        response = admin_client.patch(
            reverse("portal:manage-home-photo-detail", args=[hidden]),
            {"is_published": True},
            format="json",
        )

        assert response.status_code == 400
        assert HomePhoto.objects.filter(is_published=True).count() == 5

    def test_the_description_is_required(self, admin_client):
        response = admin_client.post(MANAGE_PHOTOS_URL, {"image": image()}, format="multipart")
        assert response.status_code == 400
        assert "description" in response.json()

    def test_reorder(self, admin_client):
        first = self.publish(admin_client, "A").json()["id"]
        second = self.publish(admin_client, "B").json()["id"]

        response = admin_client.post(
            reverse("portal:manage-home-photo-reorder"),
            {"items": [{"id": first, "order": 2}, {"id": second, "order": 1}]},
            format="json",
        )

        assert response.status_code == 200
        assert [photo["id"] for photo in response.json()] == [second, first]

    def test_extra_permission_lets_a_facilitator_manage_them(self, admin_client):
        facilitator = make_user("luis@unicesar.edu.co", role="facilitador")
        assert client_for(facilitator).get(MANAGE_PHOTOS_URL).status_code == 403

        admin_client.put(
            reverse("core:user-extra-permissions", args=[facilitator.pk]),
            {"permissions": ["portal.manage_home_photos"]},
            format="json",
        )

        # A fresh instance: the request above cached the permissions of this one.
        fresh = User.objects.get(pk=facilitator.pk)
        assert client_for(fresh).get(MANAGE_PHOTOS_URL).status_code == 200
