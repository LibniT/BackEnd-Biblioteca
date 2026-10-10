"""Integrations of the portal module with external systems (Koha OPAC)."""

import logging
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

OPAC_TIMEOUT_SECONDS = 3
USER_AGENT = "BackEnd-Biblioteca/1.0 (+availability-check)"


def is_url_available(url: str | None, timeout: float = OPAC_TIMEOUT_SECONDS) -> bool:
    """True if `url` answers with a non-error HTTP status (HU-02, CA2).

    Sends a HEAD request (falls back to GET if the server rejects HEAD) with a
    short timeout. Redirects are followed; connection, DNS, timeout and 4xx/5xx
    errors count as "not available". Never raises.
    """
    if not url or urlsplit(url).scheme not in ("http", "https"):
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
