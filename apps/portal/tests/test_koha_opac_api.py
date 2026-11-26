"""HU-02 · Acceso al catálogo OPAC de Koha desde el portal."""

from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.portal import services
from apps.portal.views import KOHA_OPAC_UNAVAILABLE_MESSAGE

ENDPOINT = reverse("portal:koha-opac")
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


@pytest.fixture
def mock_urlopen():
    # No real network requests in the tests.
    with patch("apps.portal.services.urlopen") as mocked:
        yield mocked


def test_ca1_returns_configured_url_when_opac_answers(api_client, opac_url, mock_urlopen):
    mock_urlopen.return_value = http_response(200)

    response = api_client.get(ENDPOINT)

    assert response.status_code == 200
    assert response.json() == {
        "url": OPAC,
        "available": True,
        "staff_url": None,
        "message": None,
    }
    request = mock_urlopen.call_args.args[0]
    assert (request.full_url, request.get_method()) == (OPAC, "HEAD")
    assert mock_urlopen.call_args.kwargs["timeout"] == services.OPAC_TIMEOUT_SECONDS


@pytest.mark.parametrize("error", [URLError("refused"), TimeoutError("timed out"), http_error(503)])
def test_ca2_reports_temporary_unavailability(api_client, opac_url, mock_urlopen, error):
    mock_urlopen.side_effect = error

    assert api_client.get(ENDPOINT).json() == {
        "url": OPAC,
        "available": False,
        "staff_url": None,
        "message": KOHA_OPAC_UNAVAILABLE_MESSAGE,
    }


@pytest.mark.parametrize("value", ["", "ftp://opac.biblioteca.test", "opac.biblioteca.test"])
def test_ca2_missing_or_invalid_url_is_controlled(api_client, settings, mock_urlopen, value):
    settings.KOHA_OPAC_URL = value

    body = api_client.get(ENDPOINT).json()

    assert body == {
        "url": value or None,
        "available": False,
        "staff_url": None,
        "message": KOHA_OPAC_UNAVAILABLE_MESSAGE,
    }
    mock_urlopen.assert_not_called()


@pytest.mark.django_db
def test_ca3_keeps_session_and_portal_navigation(api_client, opac_url, mock_urlopen):
    mock_urlopen.return_value = http_response(200)
    user = get_user_model().objects.create_user(
        email="lector@unicesar.edu.co",
        password="x",
        institutional_id="1001",
        first_name="Lector",
        last_name="Prueba",
        user_type="STUDENT",
    )
    api_client.force_login(user)

    api_client.get(ENDPOINT)

    assert api_client.session["_auth_user_id"] == str(user.pk)
    assert api_client.get(reverse("portal:service-list")).status_code == 200


@pytest.mark.parametrize(
    ("side_effect", "expected"),
    [
        ([http_error(405), http_response(200)], True),  # HEAD rechazado → reintenta con GET
        (http_error(302), True),  # redirección no seguida → el servidor responde
        (http_error(404), False),  # no encontrado
    ],
)
def test_is_url_available(mock_urlopen, side_effect, expected):
    mock_urlopen.side_effect = side_effect

    assert services.is_url_available(OPAC) is expected


def test_staff_login_link_when_configured(api_client, settings, mock_urlopen):
    """Answer 1.5: the library staff go straight to Koha's staff interface."""
    settings.KOHA_OPAC_URL = ""  # no availability check: only the staff link matters here
    settings.KOHA_STAFF_URL = "https://koha-staff.unicesar.edu.co/"

    body = api_client.get(ENDPOINT).json()

    assert body["staff_url"] == "https://koha-staff.unicesar.edu.co/"


def test_without_the_check_a_configured_url_is_available(api_client, settings, mock_urlopen):
    settings.KOHA_OPAC_URL, settings.KOHA_OPAC_CHECK = OPAC, False

    body = api_client.get(ENDPOINT).json()

    assert (body["url"], body["available"], body["message"]) == (OPAC, True, None)
    mock_urlopen.assert_not_called()


@pytest.mark.parametrize("url", ["", "koha.unicesar.edu.co"])
def test_without_the_check_an_empty_or_invalid_url_is_not_available(api_client, settings, url):
    settings.KOHA_OPAC_URL, settings.KOHA_OPAC_CHECK = url, False

    body = api_client.get(ENDPOINT).json()

    assert (body["available"], body["message"]) == (False, KOHA_OPAC_UNAVAILABLE_MESSAGE)
