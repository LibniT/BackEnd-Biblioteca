"""HU-02 · Acceso al catálogo OPAC de Koha desde el portal."""

import socket
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.portal import services
from apps.portal.views import KOHA_OPAC_UNAVAILABLE_MESSAGE

KOHA_OPAC_URL = reverse("portal:koha-opac")
OPAC = "https://opac.biblioteca.test"


def http_response(status=200):
    """Fake urlopen() context manager answering with `status`."""
    response = MagicMock()
    response.__enter__.return_value.status = status
    return response


def http_error(code):
    return HTTPError(OPAC, code, "error", hdrs=None, fp=None)


@pytest.fixture
def opac_url(settings):
    settings.KOHA_OPAC_URL = OPAC
    return OPAC


@pytest.fixture
def mock_urlopen():
    # No real network requests in the tests.
    with patch("apps.portal.services.urlopen") as mocked:
        yield mocked


class TestKohaOpacAccess:
    def test_is_public(self, api_client, opac_url, mock_urlopen):
        mock_urlopen.return_value = http_response(200)

        assert api_client.get(KOHA_OPAC_URL).status_code == 200

    def test_ca1_returns_configured_url_when_opac_answers(self, api_client, opac_url, mock_urlopen):
        mock_urlopen.return_value = http_response(200)

        response = api_client.get(KOHA_OPAC_URL)

        assert response.json() == {"url": OPAC, "available": True, "message": None}
        request = mock_urlopen.call_args.args[0]
        assert request.full_url == OPAC
        assert request.get_method() == "HEAD"
        assert mock_urlopen.call_args.kwargs["timeout"] == services.OPAC_TIMEOUT_SECONDS


class TestKohaOpacUnavailable:
    @pytest.mark.parametrize(
        "error",
        [
            URLError("connection refused"),
            URLError(socket.gaierror("name or service not known")),
            TimeoutError("timed out"),
            http_error(503),
        ],
        ids=["connection", "dns", "timeout", "http-503"],
    )
    def test_ca2_reports_temporary_unavailability(self, api_client, opac_url, mock_urlopen, error):
        mock_urlopen.side_effect = error

        response = api_client.get(KOHA_OPAC_URL)

        assert response.status_code == 200
        assert response.json() == {
            "url": OPAC,
            "available": False,
            "message": KOHA_OPAC_UNAVAILABLE_MESSAGE,
        }

    @pytest.mark.parametrize("value", ["", "ftp://opac.biblioteca.test", "opac.biblioteca.test"])
    def test_ca2_missing_or_invalid_url_is_controlled(
        self, api_client, settings, mock_urlopen, value
    ):
        settings.KOHA_OPAC_URL = value

        response = api_client.get(KOHA_OPAC_URL)

        assert response.status_code == 200
        body = response.json()
        assert body["available"] is False
        assert body["message"] == KOHA_OPAC_UNAVAILABLE_MESSAGE
        mock_urlopen.assert_not_called()

    def test_not_configured_returns_null_url(self, api_client, settings, mock_urlopen):
        settings.KOHA_OPAC_URL = ""

        body = api_client.get(KOHA_OPAC_URL).json()

        assert body == {"url": None, "available": False, "message": KOHA_OPAC_UNAVAILABLE_MESSAGE}


@pytest.mark.django_db
class TestReturnToPortal:
    def test_ca3_checking_the_opac_keeps_the_session(self, api_client, opac_url, mock_urlopen):
        mock_urlopen.return_value = http_response(200)
        user = get_user_model().objects.create_user(username="lector", password="x")
        api_client.force_login(user)

        api_client.get(KOHA_OPAC_URL)

        assert api_client.session["_auth_user_id"] == str(user.pk)

    def test_ca3_can_keep_browsing_the_portal(self, api_client, opac_url, mock_urlopen):
        mock_urlopen.return_value = http_response(200)

        api_client.get(KOHA_OPAC_URL)

        assert api_client.get(reverse("portal:service-list")).status_code == 200


class TestIsUrlAvailable:
    def test_falls_back_to_get_when_head_is_not_allowed(self, mock_urlopen):
        mock_urlopen.side_effect = [http_error(405), http_response(200)]

        assert services.is_url_available(OPAC) is True
        methods = [call.args[0].get_method() for call in mock_urlopen.call_args_list]
        assert methods == ["HEAD", "GET"]

    def test_unfollowed_redirect_counts_as_available(self, mock_urlopen):
        mock_urlopen.side_effect = http_error(302)

        assert services.is_url_available(OPAC) is True

    def test_not_found_counts_as_unavailable(self, mock_urlopen):
        mock_urlopen.side_effect = http_error(404)

        assert services.is_url_available(OPAC) is False
