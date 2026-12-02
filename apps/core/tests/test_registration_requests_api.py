"""Teachers and administrative staff request an account and wait for the library's approval."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Role, User, UserRole, UserType
from apps.core.rbac import NOT_PENDING_MESSAGE, PENDING_ACCOUNT_MESSAGE
from apps.core.serializers import (
    EMAIL_TAKEN_MESSAGE,
    ID_TAKEN_MESSAGE,
    STUDENT_MUST_REGISTER_MESSAGE,
)
from apps.core.serializers_token import INACTIVE_ACCOUNT_MESSAGE
from apps.core.serializers_token import PENDING_ACCOUNT_MESSAGE as LOGIN_PENDING_MESSAGE
from apps.core.tests.test_register_api import PASSWORD, payload, register

pytestmark = pytest.mark.django_db

REQUEST_URL = reverse("core:registration-request")
PENDING_URL = reverse("core:user-pending-list")
USERS_URL = reverse("core:user-search")
TOKEN_URL = reverse("core:token-obtain-pair")
REFRESH_URL = reverse("core:token-refresh")


def request_account(**changes):
    changes.setdefault("user_type", UserType.TEACHER)
    changes.setdefault("program", None)
    changes.setdefault("semester", None)
    return APIClient().post(REQUEST_URL, payload(**changes), format="json")


def approve_url(user):
    return reverse("core:user-approve", kwargs={"user_id": user.pk})


def user_url(user):
    return reverse("core:user-detail", kwargs={"user_id": user.pk})


def login(email):
    return APIClient().post(TOKEN_URL, {"email": email, "password": PASSWORD}, format="json")


@pytest.fixture
def admin():
    user = User.objects.create_user(
        email="admin@unicesar.edu.co",
        institutional_id="9001",
        first_name="Bea",
        last_name="Ruiz",
        user_type=UserType.ADMINISTRATIVE,
    )
    UserRole.objects.create(user=user, role=Role.objects.get(code="administrador"))
    client = APIClient()
    client.force_authenticate(user=user)
    client.user = user
    return client


@pytest.fixture
def pending():
    assert request_account().status_code == 201
    return User.objects.get(email="ana.perez@unicesar.edu.co")


class TestRequest:
    @pytest.mark.parametrize("user_type", [UserType.TEACHER, UserType.ADMINISTRATIVE])
    def test_saves_a_pending_account_without_tokens(self, user_type):
        response = request_account(user_type=user_type, email="Ana.Perez@UNICESAR.edu.co")

        assert response.status_code == 201
        assert response.json() == {"status": "pending"}
        user = User.objects.get(email="ana.perez@unicesar.edu.co")
        assert user.user_type == user_type
        assert not user.is_active and user.approved_at is None
        assert user.check_password(PASSWORD)
        assert user.privacy_accepted_at is not None and user.privacy_version
        assert not user.user_roles.exists()

    def test_students_use_the_registration(self):
        response = request_account(user_type=UserType.STUDENT)

        assert response.status_code == 400
        assert response.json()["user_type"] == [STUDENT_MUST_REGISTER_MESSAGE]

    def test_same_checks_as_the_registration(self):
        response = request_account(email="ana@gmail.com", accept_privacy=False)

        assert response.status_code == 400
        assert set(response.json()) == {"email", "accept_privacy"}
        assert not User.objects.exists()

    def test_email_and_id_are_unique_across_pending_and_active_accounts(self, api_client):
        assert register(api_client).status_code == 201

        same_email = request_account(email="ANA.PEREZ@unicesar.edu.co", institutional_id="2")
        same_id = request_account(email="otra@unicesar.edu.co")

        assert same_email.json()["email"] == [EMAIL_TAKEN_MESSAGE]
        assert same_id.json()["institutional_id"] == [ID_TAKEN_MESSAGE]

    def test_a_pending_email_cannot_register_as_student(self, pending, api_client):
        response = register(api_client, institutional_id="2")

        assert response.status_code == 400
        assert response.json()["email"] == [EMAIL_TAKEN_MESSAGE]


class TestPendingLogin:
    def test_the_right_password_gets_the_waiting_message(self, pending):
        response = login(pending.email)

        assert response.status_code == 403
        assert response.json()["detail"] == LOGIN_PENDING_MESSAGE

    def test_a_wrong_password_stays_a_401(self, pending):
        response = APIClient().post(
            TOKEN_URL, {"email": pending.email, "password": "otra-clave-123"}, format="json"
        )

        assert response.status_code == 401


class TestInbox:
    def test_lists_pending_accounts_oldest_first_and_hides_them_from_users(self, admin):
        request_account(email="primera@unicesar.edu.co", institutional_id="1")
        request_account(email="segunda@unicesar.edu.co", institutional_id="2")

        response = admin.get(PENDING_URL, {"page_size": 10})

        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 2 and body["next"] is None and body["previous"] is None
        assert [row["email"] for row in body["results"]] == [
            "primera@unicesar.edu.co",
            "segunda@unicesar.edu.co",
        ]
        assert set(body["results"][0]) == {
            "id",
            "email",
            "first_name",
            "last_name",
            "institutional_id",
            "user_type",
            "requested_at",
        }
        listed = [row["email"] for row in admin.get(USERS_URL).json()["results"]]
        assert listed == ["admin@unicesar.edu.co"]

    def test_only_the_library_administration(self, pending):
        client = APIClient()
        client.force_authenticate(
            user=User.objects.create_user(
                email="otro@unicesar.edu.co",
                institutional_id="3",
                first_name="Luis",
                last_name="Gil",
                user_type=UserType.TEACHER,
            )
        )

        assert client.get(PENDING_URL).status_code == 403
        assert client.post(approve_url(pending)).status_code == 403
        assert client.delete(user_url(pending)).status_code == 403


class TestApprove:
    def test_lets_the_account_log_in_without_roles(self, admin, pending):
        response = admin.post(approve_url(pending))

        assert response.status_code == 204
        pending.refresh_from_db()
        assert pending.is_active and pending.approved_at is not None
        assert pending.approved_by == admin.user
        assert not pending.user_roles.exists()
        tokens = login(pending.email)
        assert tokens.status_code == 200
        assert tokens.json()["access"]
        assert admin.get(PENDING_URL).json()["count"] == 0

    def test_a_second_approval_is_a_409(self, admin, pending):
        assert admin.post(approve_url(pending)).status_code == 204

        response = admin.post(approve_url(pending))

        assert response.status_code == 409
        assert response.json()["detail"] == NOT_PENDING_MESSAGE

    def test_an_old_retry_does_not_reactivate_a_suspended_account(self, admin, pending):
        admin.post(approve_url(pending))
        assert admin.patch(user_url(pending), {"is_active": False}).status_code == 200

        assert admin.post(approve_url(pending)).status_code == 409
        pending.refresh_from_db()
        assert not pending.is_active
        assert login(pending.email).json()["detail"] == INACTIVE_ACCOUNT_MESSAGE

    def test_the_generic_activation_does_not_skip_the_approval(self, admin, pending):
        response = admin.patch(user_url(pending), {"is_active": True})

        assert response.status_code == 400
        assert response.json()["is_active"] == [PENDING_ACCOUNT_MESSAGE]
        pending.refresh_from_db()
        assert not pending.is_active

    def test_unknown_user_is_404(self, admin, pending):
        url = approve_url(pending)
        pending.delete()
        assert admin.post(url).status_code == 404


class TestDiscard:
    def test_deletes_the_request_so_the_person_can_ask_again(self, admin, pending):
        assert admin.delete(user_url(pending)).status_code == 204

        assert not User.objects.filter(pk=pending.pk).exists()
        assert request_account().status_code == 201

    def test_an_approved_account_is_not_deleted(self, admin, pending):
        admin.post(approve_url(pending))

        assert admin.delete(user_url(pending)).status_code == 409
        assert User.objects.filter(pk=pending.pk).exists()


def test_accounts_created_any_other_way_are_approved():
    user = User.objects.create_user(
        email="x@unicesar.edu.co",
        institutional_id="4",
        first_name="X",
        last_name="Y",
        user_type=UserType.ADMINISTRATIVE,
    )
    assert user.approved_at is not None
