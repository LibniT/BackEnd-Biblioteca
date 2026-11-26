"""Integrations of the portal module with external systems (Koha OPAC, repository)."""

import logging
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from django.core.cache import cache

logger = logging.getLogger(__name__)

OPAC_TIMEOUT_SECONDS = 3
USER_AGENT = "BackEnd-Biblioteca/1.0 (+availability-check)"


def is_web_url(url: str | None) -> bool:
    return bool(url) and urlsplit(url).scheme in ("http", "https")


def is_url_available(url: str | None, timeout: float = OPAC_TIMEOUT_SECONDS) -> bool:
    """True if `url` answers with a non-error HTTP status (HU-02, CA2).

    Sends a HEAD request (falls back to GET if the server rejects HEAD) with a
    short timeout. Redirects are followed; connection, DNS, timeout and 4xx/5xx
    errors count as "not available". Never raises.
    """
    if not is_web_url(url):
        logger.warning("Koha OPAC URL is not configured or invalid: %r", url)
        return False

    for method in ("HEAD", "GET"):
        request = Request(url, method=method, headers={"User-Agent": USER_AGENT})
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.status < 400
        except HTTPError as exc:
            if method == "HEAD" and exc.code in (405, 501):
                continue
            # A redirect urllib could not follow still proves the server answers.
            if 300 <= exc.code < 400:
                return True
            logger.warning("Koha OPAC answered HTTP %s: %s", exc.code, url)
            return False
        except (OSError, HTTPException, ValueError) as exc:
            # OSError covers URLError, DNS failures, refused connections and timeouts.
            logger.warning("Koha OPAC is not reachable (%s): %s", exc, url)
            return False
    return False


REPOSITORY_CHECK_SECONDS = 5 * 60


def is_repository_available(url: str | None) -> bool:
    """is_url_available() for the Institutional Repository, cached for 5 minutes (HU-11, CA3).

    Students open the page often; the cache keeps them from waiting on a slow repository
    and from flooding it with checks.
    """
    if not url:
        return False
    return cache.get_or_set(
        f"portal:repository-available:{url}",
        lambda: is_url_available(url),
        REPOSITORY_CHECK_SECONDS,
    )
