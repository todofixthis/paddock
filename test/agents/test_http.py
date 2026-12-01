import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from paddock.agents.http import LoopbackClient
from paddock.config.errors import PaddockEnvironmentError

# Values a request carries that no error message may repeat.
HEADER_SECRET = "Bearer header-never-shown"
BODY_SECRET = "body-never-shown"
REPLY_SECRET = "reply-never-shown"


class _Fixture(ThreadingHTTPServer):
    """A loopback server that records each request and replies by path."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[dict[str, Any]] = []
        # Set to let a ``/slow`` request finish.
        self.release = threading.Event()

    @property
    def url(self) -> str:
        """The server's base URL."""
        return f"http://127.0.0.1:{self.server_port}"

    @property
    def address(self) -> str:
        """The host and port an error message should name."""
        return f"127.0.0.1:{self.server_port}"


class _Handler(BaseHTTPRequestHandler):
    """Replies ``/status/<code>`` with that status, and a few special paths."""

    server: _Fixture

    def do_GET(self) -> None:
        self._reply()

    def do_POST(self) -> None:
        self._reply()

    def _reply(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        self.server.requests.append(
            {
                "body": self.rfile.read(length),
                "headers": dict(self.headers),
                "method": self.command,
                "path": self.path,
            }
        )
        if self.path == "/slow":
            self.server.release.wait(5)
            self._send(200, b"{}")
        elif self.path == "/garbage":
            self.wfile.write(f"{REPLY_SECRET}\r\n\r\n".encode())
        elif self.path == "/redirect":
            self._send(302, b'{"moved": true}', location="/status/200")
        elif self.path == "/empty":
            self._send(200, b"")
        elif self.path == "/text":
            self._send(200, b"not json")
        else:
            status = int(self.path.rsplit("/", 1)[1])
            self._send(status, json.dumps({"status": status}).encode())

    def _send(self, status: int, body: bytes, location: str | None = None) -> None:
        self.send_response(status)
        if location is not None:
            self.send_header("Location", location)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Keep the fixture's access log out of the test output."""


@pytest.fixture
def server() -> Iterator[_Fixture]:
    """A running fixture server, shut down when the test ends."""
    httpd = _Fixture()
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    yield httpd
    httpd.release.set()
    httpd.shutdown()
    httpd.server_close()
    thread.join(5)


def _free_address() -> str:
    """A loopback host and port on which nothing listens."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"127.0.0.1:{sock.getsockname()[1]}"


@pytest.mark.parametrize("status", [200, 401, 409, 500])
def test_every_status_is_returned_with_its_json(server: _Fixture, status: int) -> None:
    """An error status is an answer like any other, returned and not raised."""
    reply = LoopbackClient(2.0).request("GET", f"{server.url}/status/{status}")
    assert reply == (status, {"status": status})


def test_request_sends_method_json_body_and_headers(server: _Fixture) -> None:
    """The server receives the method, the body as JSON, and each header given."""
    LoopbackClient(2.0).request(
        "POST",
        f"{server.url}/status/200",
        json={"username": "paddock"},
        headers={"Authorization": HEADER_SECRET},
    )
    [request] = server.requests
    assert request["method"] == "POST"
    assert json.loads(request["body"]) == {"username": "paddock"}
    assert request["headers"]["Content-Type"] == "application/json"
    assert request["headers"]["Authorization"] == HEADER_SECRET


def test_request_without_json_sends_no_body(server: _Fixture) -> None:
    """A request given no JSON carries no body and claims no content type."""
    LoopbackClient(2.0).request("GET", f"{server.url}/status/200")
    [request] = server.requests
    assert request["body"] == b""
    assert "Content-Type" not in request["headers"]


@pytest.mark.parametrize("path", ["/empty", "/text"])
def test_a_reply_that_is_not_json_parses_to_none(server: _Fixture, path: str) -> None:
    """An empty or non-JSON body is reported as no JSON, not as a failure."""
    assert LoopbackClient(2.0).request("GET", server.url + path) == (200, None)


def test_a_redirect_is_returned_and_not_followed(server: _Fixture) -> None:
    """A 302 comes back as 302, and its target is never requested."""
    reply = LoopbackClient(2.0).request(
        "GET", f"{server.url}/redirect", headers={"Authorization": HEADER_SECRET}
    )
    assert reply == (302, {"moved": True})
    assert [r["path"] for r in server.requests] == ["/redirect"]


@pytest.mark.parametrize("variable", ["HTTP_PROXY", "HTTPS_PROXY", "http_proxy"])
def test_the_hosts_proxy_is_ignored(
    server: _Fixture, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    """A proxy from the environment, which cannot reach loopback, is not used."""
    monkeypatch.setenv(variable, f"http://{_free_address()}")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    status, _ = LoopbackClient(2.0).request("GET", f"{server.url}/status/200")
    assert status == 200


def _assert_names_only_the_address(
    error: PaddockEnvironmentError, address: str
) -> None:
    """Check an error names the server's address and repeats no secret."""
    message = str(error)
    assert address in message
    for secret in (HEADER_SECRET, BODY_SECRET, REPLY_SECRET, "/private-path"):
        assert secret not in message


def test_a_timeout_stops_the_run_naming_the_address(server: _Fixture) -> None:
    """A server that does not answer in time is an environment error."""
    with pytest.raises(PaddockEnvironmentError) as exc:
        LoopbackClient(0.2).request(
            "POST",
            f"{server.url}/slow",
            json={"password": BODY_SECRET},
            headers={"Authorization": HEADER_SECRET},
        )
    _assert_names_only_the_address(exc.value, server.address)
    assert "timed out" in str(exc.value)


def test_a_refused_connection_stops_the_run_naming_the_address() -> None:
    """Nothing listening is an environment error that repeats nothing sent."""
    address = _free_address()
    with pytest.raises(PaddockEnvironmentError) as exc:
        LoopbackClient(2.0).request(
            "POST",
            f"http://{address}/private-path",
            json={"password": BODY_SECRET},
            headers={"Authorization": HEADER_SECRET},
        )
    _assert_names_only_the_address(exc.value, address)
    assert "refused" in str(exc.value)


def test_a_malformed_reply_stops_the_run_without_quoting_it(server: _Fixture) -> None:
    """A reply that is not HTTP is an environment error that does not repeat it."""
    with pytest.raises(PaddockEnvironmentError) as exc:
        LoopbackClient(2.0).request("GET", f"{server.url}/garbage")
    _assert_names_only_the_address(exc.value, server.address)
