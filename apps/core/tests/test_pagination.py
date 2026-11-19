"""Paginación común a todas las listas: la web pide `page_size`, el móvil sigue `next`."""

import pytest
from django.urls import reverse
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from apps.core.models import Role, User, UserRole, UserType
from apps.core.rbac import ADMIN_ROLE_CODE
from config.pagination import StandardPagination

USERS_URL = reverse("core:user-search")


def paginate(query, items=150):
    request = Request(APIRequestFactory().get("/", query))
    return StandardPagination().paginate_queryset(list(range(items)), request)


def test_default_page_size_is_20():
    assert len(paginate({})) == 20


def test_client_chooses_the_page_size():
    assert len(paginate({"page_size": 10})) == 10


def test_page_size_is_capped_at_100():
    assert len(paginate({"page_size": 500})) == 100


@pytest.mark.django_db
def test_pages_do_not_repeat_or_skip_users_with_the_same_name():
    admin = User.objects.create_user(
        email="admin@unicesar.edu.co",
        institutional_id="9000",
        first_name="Admin",
        last_name="Biblioteca",
        user_type=UserType.ADMINISTRATIVE,
    )
    UserRole.objects.create(user=admin, role=Role.objects.get(code=ADMIN_ROLE_CODE))
    for number in range(14):  # same name: only the pk keeps the order stable
        User.objects.create_user(
            email=f"ana{number}@unicesar.edu.co",
            institutional_id=f"10{number}",
            first_name="Ana",
            last_name="Pérez",
            user_type=UserType.STUDENT,
        )
    client = APIClient()
    client.force_authenticate(user=admin)

    first = client.get(USERS_URL, {"page_size": 10}).json()
    second = client.get(first["next"]).json()

    assert first["count"] == 15
    assert len(first["results"]) == 10
    assert second["next"] is None
    ids = [user["id"] for user in first["results"] + second["results"]]
    assert len(set(ids)) == 15
