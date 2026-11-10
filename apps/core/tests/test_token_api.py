"""Login with JWT (HU-05, parcial): the token carries the roles, and a deactivated
account cannot keep using or renewing its tokens."""

import secrets

import jwt
import pytest
from django.conf import settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Role, User, UserRole, UserType

pytestmark = pytest.mark.django_db

TOKEN_URL = reverse("core:token-obtain-pair")
REFRESH_URL = reverse("core:token-refresh")
# Generated on each run: no credential is written in the code.
PASSWORD = secrets.token_urlsafe(16)


@pytest.fixture
def admin():
    user = User.objects.create_user(
        email="admin@unicesar.edu.co",
        password=PASSWORD,
        institutional_id="T-1",
        first_name="Ana",
        last_name="Pérez",
        user_type=UserType.ADMINISTRATIVE,
    )
    UserRole.objects.create(user=user, role=Role.objects.get(code="administrador"))
    return user


def login(user):
    response = APIClient().post(TOKEN_URL, {"email": user.email, "password": PASSWORD})
    assert response.status_code == 200
    return response.json()


def test_the_access_token_carries_roles_and_permissions(admin):
    tokens = login(admin)

    claims = jwt.decode(tokens["access"], settings.SECRET_KEY, algorithms=["HS256"])
    assert claims["roles"] == ["administrador"]
    assert "statistics.view_reports" in claims["permissions"]
    assert claims["is_active"] is True


def test_wrong_password_is_401(admin):
    response = APIClient().post(TOKEN_URL, {"email": admin.email, "password": PASSWORD[::-1]})

    assert response.status_code == 401


def test_a_deactivated_account_cannot_use_nor_renew_its_tokens(admin):
    tokens = login(admin)
    admin.is_active = False
    admin.save(update_fields=["is_active"])
    client = APIClient()

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert client.get(reverse("core:my-profile")).status_code == 401
    client.credentials()
    assert client.post(REFRESH_URL, {"refresh": tokens["refresh"]}).status_code == 401
