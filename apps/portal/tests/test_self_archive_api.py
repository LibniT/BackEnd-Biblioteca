"""HU-11 · Consultar orientación de autoarchivo (CA1-CA3)."""

from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from apps.portal.models import Content, ContentStatus
from apps.portal.views import REPOSITORY_UNAVAILABLE_MESSAGE, SELF_ARCHIVE_NOT_PUBLISHED_MESSAGE
from apps.system_config.models import GeneralParameter

pytestmark = pytest.mark.django_db

GUIDE_URL = reverse("portal:self-archive")
STATUS_URL = reverse("portal:repository-status")
REPOSITORY = "https://repositorio.unicesar.test/deposito"


def http_response(status=200):
    response = MagicMock()
    response.__enter__.return_value.status = status
    return response


@pytest.fixture(autouse=True)
def _empty_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def mock_urlopen():
    # No real network requests in the tests.
    with patch("apps.portal.services.urlopen") as mocked:
        yield mocked


@pytest.fixture
def repository_url():
    GeneralParameter.objects.filter(code="repository-url").update(value=REPOSITORY)


@pytest.fixture
def published_guide():
    guide = Content.objects.get(slug="autoarchivo")
    guide.status = ContentStatus.PUBLISHED
    guide.published_at = timezone.now()
    guide.save()
    return guide


class TestSeededAsPending:
    def test_the_guide_starts_as_a_draft_marked_pending(self):
        guide = Content.objects.get(slug="autoarchivo")

        assert guide.status == ContentStatus.DRAFT
        assert "[PENDIENTE" in guide.body
        for section in ("Procedimiento", "Requisitos", "Formatos", "Metadatos"):
            assert section in guide.body

    def test_the_repository_url_starts_empty(self):
        assert GeneralParameter.objects.get(code="repository-url").value == ""


class TestCA1PublishedGuide:
    def test_anyone_sees_the_published_guide(self, api_client, published_guide, repository_url):
        response = api_client.get(GUIDE_URL)

        assert response.status_code == 200
        body = response.json()
        assert body["guide"]["title"] == published_guide.title
        assert "Metadatos" in body["guide"]["body"]
        assert body["guide"]["published_at"] is not None
        assert body["message"] is None

    def test_unpublished_guide_shows_a_message(self, api_client):
        response = api_client.get(GUIDE_URL)

        assert response.status_code == 200
        assert response.json() == {
            "guide": None,
            "repository_url": None,
            "message": SELF_ARCHIVE_NOT_PUBLISHED_MESSAGE,
        }

    def test_hidden_guide_is_not_shown(self, api_client, published_guide):
        published_guide.status = ContentStatus.HIDDEN
        published_guide.save()

        assert api_client.get(GUIDE_URL).json()["guide"] is None


class TestCA2DepositLink:
    def test_the_guide_gives_the_deposit_url(self, api_client, published_guide, repository_url):
        assert api_client.get(GUIDE_URL).json()["repository_url"] == REPOSITORY

    def test_available_repository_gives_the_url_to_redirect(
        self, api_client, repository_url, mock_urlopen
    ):
        mock_urlopen.return_value = http_response(200)

        response = api_client.get(STATUS_URL)

        assert response.status_code == 200
        assert response.json() == {"url": REPOSITORY, "available": True, "message": None}


class TestCA3RepositoryNotAvailable:
    def test_timeout(self, api_client, repository_url, mock_urlopen):
        mock_urlopen.side_effect = TimeoutError("timed out")

        body = api_client.get(STATUS_URL).json()

        assert body == {
            "url": REPOSITORY,
            "available": False,
            "message": REPOSITORY_UNAVAILABLE_MESSAGE,
        }

    def test_server_error(self, api_client, repository_url, mock_urlopen):
        mock_urlopen.side_effect = HTTPError(REPOSITORY, 503, "unavailable", hdrs=None, fp=None)

        assert api_client.get(STATUS_URL).json()["available"] is False

    def test_missing_url_is_not_available_and_not_checked(self, api_client, mock_urlopen):
        body = api_client.get(STATUS_URL).json()

        assert body == {"url": None, "available": False, "message": REPOSITORY_UNAVAILABLE_MESSAGE}
        mock_urlopen.assert_not_called()

    def test_the_check_is_cached(self, api_client, repository_url, mock_urlopen):
        mock_urlopen.return_value = http_response(200)

        api_client.get(STATUS_URL)
        api_client.get(STATUS_URL)

        assert mock_urlopen.call_count == 1
