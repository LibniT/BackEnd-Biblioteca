"""HU-06 · Gestionar perfil de usuario."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import User, UserType
from apps.core.serializers import PHONE_MESSAGE

pytestmark = pytest.mark.django_db

PROFILE_URL = reverse("core:my-profile")


def make_user(email, institutional_id, **extra):
    extra.setdefault("first_name", "Ana")
    extra.setdefault("last_name", "Pérez")
    extra.setdefault("user_type", UserType.STUDENT)
    return User.objects.create_user(email=email, institutional_id=institutional_id, **extra)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def student():
    return make_user(
        "ana@unicesar.edu.co",
        "1001",
        program="Ingeniería de Sistemas",
        semester="5",
        phone="3001234567",
    )


class TestAccess:
    def test_anonymous_cannot_read_profile(self, api_client):
        assert api_client.get(PROFILE_URL).status_code in (401, 403)

    def test_anonymous_cannot_update_profile(self, api_client):
        response = api_client.patch(PROFILE_URL, {"phone": "300"}, format="json")
        assert response.status_code in (401, 403)

    def test_put_is_not_allowed(self, student):
        response = client_for(student).put(PROFILE_URL, {"phone": "300"}, format="json")
        assert response.status_code == 405


class TestCA1ReadProfile:
    def test_returns_institutional_and_editable_fields(self, student):
        response = client_for(student).get(PROFILE_URL)

        assert response.status_code == 200
        assert response.json() == {
            "id": str(student.pk),
            "institutional_id": "1001",
            "email": "ana@unicesar.edu.co",
            "first_name": "Ana",
            "last_name": "Pérez",
            "user_type": UserType.STUDENT,
            "user_type_display": "Estudiante",
            "program": "Ingeniería de Sistemas",
            "department": "",
            "semester": "5",
            "phone": "3001234567",
            "campus": "",
            "campus_display": "",
            "faculty": "",
            "position": "",
            "photo": None,
            "signature": None,
            "is_active": True,
            "privacy_accepted_at": None,
            "privacy_version": "",
            "privacy_acceptance_required": True,
        }

    def test_each_user_sees_only_their_own_profile(self, student):
        teacher = make_user(
            "luis@unicesar.edu.co", "2002", first_name="Luis", user_type=UserType.TEACHER
        )

        assert client_for(student).get(PROFILE_URL).json()["email"] == "ana@unicesar.edu.co"
        assert client_for(teacher).get(PROFILE_URL).json()["email"] == "luis@unicesar.edu.co"


class TestCA2InstitutionalDataIsReadOnly:
    def test_institutional_fields_are_ignored(self, student):
        response = client_for(student).patch(
            PROFILE_URL,
            {
                "email": "otro@unicesar.edu.co",
                "institutional_id": "9999",
                "first_name": "Otro",
                "last_name": "Nombre",
                "user_type": UserType.ADMINISTRATIVE,
                "is_active": False,
                "id": "00000000-0000-0000-0000-000000000000",
            },
            format="json",
        )

        assert response.status_code == 200
        student.refresh_from_db()
        assert student.email == "ana@unicesar.edu.co"
        assert student.institutional_id == "1001"
        assert student.first_name == "Ana"
        assert student.last_name == "Pérez"
        assert student.user_type == UserType.STUDENT
        assert student.is_active is True
        assert response.json()["email"] == "ana@unicesar.edu.co"

    def test_privilege_fields_cannot_be_set(self, student):
        client_for(student).patch(
            PROFILE_URL, {"is_staff": True, "is_superuser": True}, format="json"
        )

        student.refresh_from_db()
        assert student.is_staff is False
        assert student.is_superuser is False

    def test_editable_fields_change_while_institutional_ones_are_ignored(self, student):
        response = client_for(student).patch(
            PROFILE_URL, {"phone": "3109998877", "email": "otro@unicesar.edu.co"}, format="json"
        )

        assert response.status_code == 200
        student.refresh_from_db()
        assert student.phone == "3109998877"
        assert student.email == "ana@unicesar.edu.co"


class TestCA3UpdateProfile:
    def test_valid_data_is_saved(self, student):
        payload = {
            "phone": "3001234567",
            "program": "Licenciatura en Matemáticas",
            "department": "Facultad de Educación",
            "semester": "2026-1",
        }

        response = client_for(student).patch(PROFILE_URL, payload, format="json")

        assert response.status_code == 200
        body = response.json()
        assert {key: body[key] for key in payload} == payload
        assert body["institutional_id"] == "1001"
        student.refresh_from_db()
        assert student.phone == "3001234567"
        assert student.program == "Licenciatura en Matemáticas"
        assert student.department == "Facultad de Educación"
        assert student.semester == "2026-1"

    @pytest.mark.parametrize(
        "phone", ["300 123 4567", "300-123-4567", "+57 3001234567", "+57 300 123 4567"]
    )
    def test_phone_is_saved_as_its_10_digits(self, student, phone):
        response = client_for(student).patch(PROFILE_URL, {"phone": phone}, format="json")

        assert response.status_code == 200
        assert response.json()["phone"] == "3001234567"

    def test_partial_update_keeps_other_fields(self, student):
        client_for(student).patch(PROFILE_URL, {"semester": "6"}, format="json")

        student.refresh_from_db()
        assert student.semester == "6"
        assert student.program == "Ingeniería de Sistemas"
        assert student.phone == "3001234567"

    def test_fields_can_be_cleared(self, student):
        response = client_for(student).patch(
            PROFILE_URL, {"phone": "", "semester": ""}, format="json"
        )

        assert response.status_code == 200
        student.refresh_from_db()
        assert student.phone == ""
        assert student.semester == ""

    def test_update_only_touches_the_logged_in_user(self, student):
        other = make_user("luis@unicesar.edu.co", "2002", phone="3110000000")

        client_for(student).patch(PROFILE_URL, {"phone": "3001112233"}, format="json")

        other.refresh_from_db()
        assert other.phone == "3110000000"


class TestCA4InvalidData:
    @pytest.mark.parametrize(
        ("payload", "field", "message"),
        [
            ({"phone": "300-ABC-123"}, "phone", PHONE_MESSAGE),
            ({"phone": "+-()"}, "phone", PHONE_MESSAGE),
            ({"phone": "300123456"}, "phone", PHONE_MESSAGE),  # 9 digits
            ({"phone": "30012345678"}, "phone", PHONE_MESSAGE),  # 11 digits
            ({"phone": "6015551234"}, "phone", PHONE_MESSAGE),  # landline
            ({"phone": "(300) 123-4567"}, "phone", PHONE_MESSAGE),
            ({"phone": "+1 3001234567"}, "phone", PHONE_MESSAGE),
            ({"phone": "1" * 21}, "phone", "El teléfono no puede superar 20 caracteres."),
            (
                {"program": "x" * 151},
                "program",
                "El programa académico no puede superar 150 caracteres.",
            ),
            (
                {"department": "x" * 151},
                "department",
                "La dependencia no puede superar 150 caracteres.",
            ),
            ({"semester": "1" * 11}, "semester", "El semestre no puede superar 10 caracteres."),
            (
                {"semester": "quinto"},
                "semester",
                "El semestre debe ser un número (p. ej. 5) o un periodo académico (p. ej. 2026-1).",
            ),
            (
                {"phone": None},
                "phone",
                "El teléfono no puede ser nulo; envía un texto vacío para borrarlo.",
            ),
        ],
    )
    def test_invalid_data_is_rejected_in_spanish(self, student, payload, field, message):
        response = client_for(student).patch(PROFILE_URL, payload, format="json")

        assert response.status_code == 400
        assert response.json()[field] == [message]

    def test_nothing_is_saved_when_one_field_is_invalid(self, student):
        response = client_for(student).patch(
            PROFILE_URL, {"program": "Derecho", "phone": "abc"}, format="json"
        )

        assert response.status_code == 400
        student.refresh_from_db()
        assert student.program == "Ingeniería de Sistemas"
        assert student.phone == "3001234567"


def test_profile_endpoint_is_documented(client):
    schema = client.get(reverse("schema"), {"format": "json"}).json()

    operations = schema["paths"]["/api/v1/me/"]
    assert set(operations) >= {"get", "patch"}
    assert operations["get"]["tags"] == ["core"]
    assert operations["patch"]["tags"] == ["core"]
