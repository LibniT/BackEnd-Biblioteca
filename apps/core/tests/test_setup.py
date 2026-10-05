import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse


def test_custom_user_model_is_active():
    assert get_user_model()._meta.label == "core.User"


@pytest.mark.django_db
def test_health_check(client):
    response = client.get(reverse("core:health"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


@pytest.mark.django_db
def test_openapi_schema_is_generated(client):
    response = client.get(reverse("schema"))
    assert response.status_code == 200


@pytest.mark.django_db
def test_swagger_docs_page_loads(client):
    response = client.get(reverse("swagger-ui"))
    assert response.status_code == 200
