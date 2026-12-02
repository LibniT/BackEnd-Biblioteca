"""Self-registration with the institutional e-mail and acceptance of the data policy."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import User, UserType
from apps.core.serializers import (
    DOMAIN_MESSAGE,
    EMAIL_TAKEN_MESSAGE,
    ID_TAKEN_MESSAGE,
    PRIVACY_REQUIRED_MESSAGE,
    STUDENT_DATA_MESSAGE,
)
from apps.system_config.models import GeneralParameter

pytestmark = pytest.mark.django_db

REGISTER_URL = reverse("core:register")
TOKEN_URL = reverse("core:token-obtain-pair")
PROFILE_URL = reverse("core:my-profile")
ACCEPT_URL = reverse("core:my-privacy-acceptance")
PASSWORD = "Biblioteca-2026!"


def payload(**changes):
    data = {
        "email": "ana.perez@unicesar.edu.co",
        "password": PASSWORD,
        "institutional_id": "1065000001",
        "first_name": "Ana",
        "last_name": "Pérez",
        "user_type": UserType.STUDENT,
        "program": "Ingeniería de Sistemas",
        "semester": "5",
        "phone": "300 123 4567",
        "accept_privacy": True,
    }
    data.update(changes)
    return {key: value for key, value in data.items() if value is not None}


def register(api_client, **changes):
    return api_client.post(REGISTER_URL, payload(**changes), format="json")


class TestRegister:
    def test_creates_an_active_account_without_roles_that_can_log_in(self, api_client):
        response = register(api_client, email="Ana.Perez@UNICESAR.edu.co")

        assert response.status_code == 201
        body = response.json()
        assert body["email"] == "ana.perez@unicesar.edu.co"
        assert body["phone"] == "3001234567"
        assert body["privacy_version"] == "Acuerdo 019 de 2020"
        assert body["privacy_accepted_at"] is not None
        assert body["privacy_acceptance_required"] is False
        assert "password" not in body
        user = User.objects.get(email="ana.perez@unicesar.edu.co")
        assert user.is_active and not user.is_staff and not user.is_superuser
        assert not user.user_roles.exists()
        login = api_client.post(
            TOKEN_URL, {"email": user.email, "password": PASSWORD}, format="json"
        )
        assert login.status_code == 200

    def test_privilege_fields_are_ignored(self, api_client):
        response = register(api_client, is_staff=True, is_superuser=True, roles=["administrador"])

        assert response.status_code == 201
        user = User.objects.get(email="ana.perez@unicesar.edu.co")
        assert not user.is_staff and not user.is_superuser
        assert not user.user_roles.exists()

    @pytest.mark.parametrize(
        "email", ["ana@gmail.com", "ana@unicesar.edu.co.evil.com", "ana@mail.unicesar.edu.com"]
    )
    def test_only_the_institutional_domain(self, api_client, email):
        response = register(api_client, email=email)

        assert response.status_code == 400
        assert response.json()["email"] == [DOMAIN_MESSAGE]
        assert not User.objects.exists()

    def test_the_email_is_unique_without_case(self, api_client):
        assert register(api_client).status_code == 201

        response = register(api_client, email="ANA.PEREZ@unicesar.edu.co", institutional_id="2")

        assert response.status_code == 400
        assert response.json()["email"] == [EMAIL_TAKEN_MESSAGE]

    def test_the_institutional_id_is_unique(self, api_client):
        assert register(api_client).status_code == 201

        response = register(api_client, email="otra@unicesar.edu.co")

        assert response.status_code == 400
        assert response.json()["institutional_id"] == [ID_TAKEN_MESSAGE]

    @pytest.mark.parametrize("accept", [False, None])
    def test_the_data_policy_must_be_accepted(self, api_client, accept):
        response = register(api_client, accept_privacy=accept)

        assert response.status_code == 400
        assert "accept_privacy" in response.json()
        if accept is False:
            assert response.json()["accept_privacy"] == [PRIVACY_REQUIRED_MESSAGE]
        assert not User.objects.exists()

    @pytest.mark.parametrize("password", ["12345678", "corta", "ana.perez"])
    def test_weak_passwords_are_rejected(self, api_client, password):
        response = register(api_client, password=password)

        assert response.status_code == 400
        assert response.json()["password"]
        assert not User.objects.exists()

    def test_students_need_program_and_semester(self, api_client):
        response = register(api_client, program="", semester=None)

        assert response.status_code == 400
        assert response.json() == {
            "program": [STUDENT_DATA_MESSAGE],
            "semester": [STUDENT_DATA_MESSAGE],
        }

    def test_teachers_do_not_need_program_or_semester(self, api_client):
        response = register(api_client, user_type=UserType.TEACHER, program=None, semester=None)

        assert response.status_code == 201

    def test_profile_fields_are_validated(self, api_client):
        response = register(api_client, phone="12345")

        assert response.status_code == 400
        assert "phone" in response.json()

    @pytest.mark.parametrize("field", ["first_name", "last_name", "user_type"])
    def test_required_fields(self, api_client, field):
        response = register(api_client, **{field: None})

        assert response.status_code == 400
        assert field in response.json()


@pytest.mark.parametrize("kind", [UserType.TEACHER, UserType.ADMINISTRATIVE])
def test_pending_registration_requires_approval(api_client, kind):
    response = register(api_client, user_type=kind, is_active=True, pending_approval=False)
    assert response.status_code == 201 and not response.data["is_active"]
    user = User.objects.get(pk=response.data["id"])
    credentials = {"email": user.email, "password": PASSWORD}
    assert api_client.post(TOKEN_URL, credentials).status_code == 403
    assert register(api_client, email=user.email.upper()).json()["email"] == [EMAIL_TAKEN_MESSAGE]
    queue = reverse("core:pending-accounts")
    approve = reverse("core:approve-account", args=[user.pk])
    other = User.objects.create_user(email="otra@unicesar.edu.co", institutional_id="99")
    reviewer = APIClient()
    reviewer.force_authenticate(user=other)
    assert reviewer.get(queue).status_code == 403
    assert reviewer.post(approve).status_code == 403
    reviewer.force_authenticate(
        user=User.objects.create_superuser(email="admin@unicesar.edu.co", institutional_id="100")
    )
    assert [str(row["id"]) for row in reviewer.get(queue).data["results"]] == [str(user.pk)]
    detail = reverse("core:user-detail", args=[user.pk])
    assert reviewer.patch(detail, {"is_active": True}).status_code == 400
    assert reviewer.post(approve).status_code == 204
    assert api_client.post(TOKEN_URL, credentials).status_code == 200
    assert reviewer.patch(detail, {"is_active": False}).status_code == 200
    assert reviewer.get(queue).data["count"] == 0
    assert reviewer.post(approve).status_code == 404
    user.refresh_from_db()
    assert not user.is_active


class TestPrivacyAcceptance:
    @pytest.fixture
    def old_user(self):
        """An account created before the registration existed: nothing accepted."""
        return User.objects.create_user(
            email="luis@unicesar.edu.co",
            institutional_id="2002",
            first_name="Luis",
            last_name="Gómez",
            user_type=UserType.TEACHER,
        )

    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_an_account_without_acceptance_is_asked_for_it(self, old_user):
        body = self.client_for(old_user).get(PROFILE_URL).json()

        assert body["privacy_acceptance_required"] is True
        assert body["privacy_accepted_at"] is None

    def test_accepting_records_the_version_and_the_date(self, old_user):
        response = self.client_for(old_user).post(ACCEPT_URL)

        assert response.status_code == 200
        assert response.json()["privacy_acceptance_required"] is False
        old_user.refresh_from_db()
        assert old_user.privacy_version == "Acuerdo 019 de 2020"
        assert old_user.privacy_accepted_at is not None

    def test_a_new_version_asks_again(self, old_user):
        client = self.client_for(old_user)
        client.post(ACCEPT_URL)
        GeneralParameter.objects.filter(code="privacy-policy-version").update(value="2027-1")

        assert client.get(PROFILE_URL).json()["privacy_acceptance_required"] is True
        client.post(ACCEPT_URL)
        assert client.get(PROFILE_URL).json()["privacy_version"] == "2027-1"

    def test_anonymous_cannot_accept(self, api_client):
        assert api_client.post(ACCEPT_URL).status_code == 401


def test_registration_shares_the_login_limit(api_client):
    for _ in range(10):
        register(api_client, email="x@gmail.com")

    assert register(api_client).status_code == 429
