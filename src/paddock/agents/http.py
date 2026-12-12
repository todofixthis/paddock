import http.client
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from json import JSONDecodeError, dumps, loads
from typing import Any

from paddock.config.errors import PaddockEnvironmentError


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect, so the caller reads one as an answer.

    Following one would send the request's credentials wherever it points.
    """

    def http_error_302(self, *args: object, **kwargs: object) -> None:
        """Decline, which leaves the reply to be raised as an HTTP error."""
        return

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class LoopbackClient:
    """A JSON-over-HTTP client for a server paddock published on loopback.

    It never follows a redirect, and never uses a proxy from the
    environment: a proxy would not reach loopback, so with one set every
    request would fail.
    """

    def __init__(self, timeout: float) -> None:
        """Initialises the client.

        Args:
            timeout: Seconds one request may take before it fails.
        """
        self._timeout = timeout
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirects()
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        json: object = None,
        headers: Mapping[str, str] | None = None,
    ) -> tuple[int, Any]:
        """Send one request and return the server's answer, whatever it is.

        An error status is an answer: only a request that gets no HTTP
        reply raises.

        Args:
            method: The HTTP method.
            url: The full URL.
            json: A value to send as the JSON body; ``None`` sends no body.
            headers: Further request headers.

        Returns:
            The status, and the reply body parsed as JSON, or ``None``
            where the body is empty or not JSON.

        Raises:
            PaddockEnvironmentError: If the server gives no HTTP reply in
                time. It names the server's host and port only, never a
                header or a body.
        """
        all_headers = dict(headers or {})
        data = None
        if json is not None:
            data = dumps(json).encode()
            all_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            url, data=data, headers=all_headers, method=method
        )
        try:
            status, body = self._send(request)
        except (OSError, http.client.HTTPException) as e:
            # Chained from nothing: the cause's text can quote the reply.
            raise PaddockEnvironmentError(
                f"[agent.server] No answer from the server at "
                f"{self._address(url)}: {self._describe(e)}"
            ) from None
        return status, self._parse(body)

    def _send(self, request: urllib.request.Request) -> tuple[int, bytes]:
        """Return the reply's status and body, for an error status too."""
        try:
            with self._opener.open(request, timeout=self._timeout) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    @staticmethod
    def _parse(body: bytes) -> Any:
        """Parse a reply body as JSON, or return ``None`` if it is not."""
        try:
            return loads(body)
        except (JSONDecodeError, UnicodeDecodeError):
            return None

    @staticmethod
    def _address(url: str) -> str:
        """The URL's host and port, without its path, query or userinfo."""
        parts = urllib.parse.urlsplit(url)
        return f"{parts.hostname}:{parts.port}" if parts.port else str(parts.hostname)

    @staticmethod
    def _describe(error: Exception) -> str:
        """Say why a request failed, in words that are paddock's own.

        The exception's text is never used: a malformed reply's quotes
        what the server sent.
        """
        # urllib wraps a failure to connect, with the cause as ``reason``.
        cause = error.reason if isinstance(error, urllib.error.URLError) else error
        if isinstance(cause, TimeoutError):
            return "the request timed out"
        if isinstance(cause, ConnectionRefusedError):
            return "the connection was refused"
        return "the request failed"
