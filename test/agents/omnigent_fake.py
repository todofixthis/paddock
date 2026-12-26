"""An in-memory stand-in for the Omnigent server's account and session routes.

It answers with the statuses and reply shapes of omnigent 0.23.0's
``server/routes/accounts_auth.py``: an account's id is its username, a
login is refused with 401 whether the user is unknown or the password is
wrong, a taken name is 409 without spending the invite, and an admin
route without an admin's token is 403. ``GET /health`` answers 200 to
anyone, as the real server's does.

The session routes answer as omnigent 0.26.0's do: ``GET /v1/sessions``
lists conversations newest first, ``GET /v1/sessions/<id>`` gives one or
a 404, and both refuse a caller without a valid token with 401.
"""

import json
import secrets
import threading
import time
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# The lifetime the fake gives a login token, as the real server's default.
EXPIRES_IN = 8 * 60 * 60


class OmnigentFake(ThreadingHTTPServer):
    """A loopback server holding accounts, invites and tokens in memory."""

    daemon_threads = True

    def __init__(
        self, admin_username: str | None = None, admin_password: str | None = None
    ) -> None:
        """Initialises the server, with an admin account if one is named."""
        super().__init__(("127.0.0.1", 0), _Handler)
        # Guards every attribute below: each request runs in its own thread.
        self.lock = threading.Lock()
        # Username to password and admin flag.
        self.accounts: dict[str, dict[str, Any]] = {}
        # Invites minted and not yet redeemed.
        self.invites: set[str] = set()
        self.invites_minted = 0
        # Login token to username.
        self.tokens: dict[str, str] = {}
        # Usernames a refresh grant was issued to, in order.
        self.refresh_grants: list[str] = []
        # Usernames whose password was reset, in order.
        self.resets: list[str] = []
        # The conversations, as the rows the session routes answer with.
        self.sessions: list[dict[str, Any]] = []
        # One entry per request received. ``path`` is without the query
        # string, which ``query`` holds.
        self.requests: list[dict[str, Any]] = []
        # ``"METHOD /path"`` to a status to answer with instead, and to a
        # reply body to send with a 200 instead of the route's own.
        self.failures: dict[str, int] = {}
        self.replies: dict[str, Any] = {}
        # Whether a login asking for a refresh token gets one.
        self.issue_refresh = True
        if admin_username is not None:
            self.add_account(admin_username, str(admin_password), is_admin=True)

    @property
    def url(self) -> str:
        """The server's base URL."""
        return f"http://127.0.0.1:{self.server_port}"

    def add_account(self, username: str, password: str, is_admin: bool = False) -> None:
        """Create an account directly, as if it had always been there."""
        with self.lock:
            self.accounts[username] = {"is_admin": is_admin, "password": password}

    def paths(self) -> list[str]:
        """The method and path of each request received, in order."""
        with self.lock:
            return [f"{r['method']} {r['path']}" for r in self.requests]

    @contextmanager
    def running(self) -> Iterator["OmnigentFake"]:
        """Serve in a thread for the length of the block."""
        thread = threading.Thread(
            target=self.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        thread.start()
        try:
            yield self
        finally:
            self.shutdown()
            self.server_close()
            thread.join(5)


class _Handler(BaseHTTPRequestHandler):
    """Routes one request to the fake's account logic."""

    server: OmnigentFake

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        body = json.loads(raw) if raw else None
        path, _, query = self.path.partition("?")
        route = f"{self.command} {path}"
        with self.server.lock:
            self.server.requests.append(
                {
                    "body": body,
                    "headers": dict(self.headers),
                    "method": self.command,
                    "path": path,
                    "query": query,
                }
            )
            if route in self.server.failures:
                status, reply = self.server.failures[route], {"error": "forced"}
            elif route in self.server.replies:
                status, reply = 200, self.server.replies[route]
            else:
                status, reply = self._route(route, path, body)
        payload = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _route(self, route: str, path: str, body: Any) -> tuple[int, Any]:
        if route == "GET /health":
            return 200, {"status": "ok"}
        if route == "POST /auth/login":
            return self._login(body)
        if route == "GET /auth/me":
            return self._me()
        if route == "POST /auth/invite":
            return self._invite(body)
        if route == "POST /auth/register":
            return self._register(body)
        if route == "GET /auth/users":
            return self._users()
        if route == "GET /v1/sessions":
            return self._list_sessions()
        parts = path.split("/")
        if route.startswith("POST /auth/users/") and parts[4:] == ["reset"]:
            return self._reset(parts[3])
        if route.startswith("GET /v1/sessions/") and len(parts) == 4:
            return self._get_session(urllib.parse.unquote(parts[3]))
        return 404, {"detail": "Not Found"}

    def _caller(self) -> str | None:
        """The username the request's bearer token belongs to, if any."""
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        return self.server.tokens.get(token) if scheme == "Bearer" else None

    def _is_admin(self) -> bool:
        caller = self._caller()
        return caller is not None and self.server.accounts[caller]["is_admin"]

    def _session(self, username: str) -> dict[str, Any]:
        """Mint a login token for an account and build the reply around it."""
        token = f"token-{secrets.token_urlsafe(8)}"
        self.server.tokens[token] = username
        account = self.server.accounts[username]
        return {
            "token": token,
            "expires_in": EXPIRES_IN,
            "user": {"id": username, "is_admin": account["is_admin"]},
        }

    def _login(self, body: Any) -> tuple[int, Any]:
        username = str(body["username"]).strip().lower()
        account = self.server.accounts.get(username)
        if account is None or account["password"] != body["password"]:
            return 401, {"error": "invalid username or password"}
        reply = self._session(username)
        if body.get("issue_refresh") is True and self.server.issue_refresh:
            reply["refresh_token"] = f"refresh-{secrets.token_urlsafe(8)}"
            self.server.refresh_grants.append(username)
        return 200, reply

    def _me(self) -> tuple[int, Any]:
        caller = self._caller()
        if caller is None:
            return 401, {"error": "not authenticated"}
        account = self.server.accounts[caller]
        return 200, {
            "id": caller,
            "is_admin": account["is_admin"],
            "created_at": 0,
            "last_login_at": 0,
        }

    def _invite(self, body: Any) -> tuple[int, Any]:
        if not self._is_admin():
            return 403, {"error": "admin only"}
        invite = f"invite-{secrets.token_urlsafe(8)}"
        self.server.invites.add(invite)
        self.server.invites_minted += 1
        return 200, {
            "token": invite,
            "register_url": f"{self.server.url}/register?invite={invite}",
            "expires_at": int(time.time()) + 72 * 60 * 60,
            "is_admin": bool(body.get("is_admin", False)),
        }

    def _register(self, body: Any) -> tuple[int, Any]:
        if not 8 <= len(body["password"]) <= 1024:
            return 422, {"detail": [{"msg": "String should have at least 8"}]}
        username = str(body["username"]).strip().lower()
        if username in self.server.accounts:
            return 409, {"error": "username already taken"}
        if body["invite"] not in self.server.invites:
            return 400, {"error": "invite invalid or expired"}
        self.server.invites.remove(body["invite"])
        self.server.accounts[username] = {
            "is_admin": False,
            "password": body["password"],
        }
        return 200, self._session(username)

    def _users(self) -> tuple[int, Any]:
        if not self._is_admin():
            return 403, {"error": "admin only"}
        return 200, {
            "users": [
                {
                    "id": username,
                    "is_admin": account["is_admin"],
                    "created_at": 0,
                    "last_login_at": None,
                    "has_password": True,
                }
                for username, account in self.server.accounts.items()
            ]
        }

    def _reset(self, username: str) -> tuple[int, Any]:
        if not self._is_admin():
            return 403, {"error": "admin only"}
        if username not in self.server.accounts:
            return 404, {"error": "not found"}
        new_password = f"reset-{secrets.token_urlsafe(16)}"
        self.server.accounts[username]["password"] = new_password
        self.server.resets.append(username)
        # A reset signs out every client of the account.
        for token in [t for t, u in self.server.tokens.items() if u == username]:
            del self.server.tokens[token]
        return 200, {"id": username, "new_password": new_password}

    def _list_sessions(self) -> tuple[int, Any]:
        if self._caller() is None:
            return 401, {"error": "not authenticated"}
        newest_first = sorted(
            self.server.sessions, key=lambda row: row["created_at"], reverse=True
        )
        return 200, {"object": "list", "data": newest_first, "has_more": False}

    def _get_session(self, session_id: str) -> tuple[int, Any]:
        if self._caller() is None:
            return 401, {"error": "not authenticated"}
        for row in self.server.sessions:
            if row["id"] == session_id:
                return 200, row
        return 404, {"error": "not found"}

    def log_message(self, format: str, *args: object) -> None:
        """Keep the fake's access log out of the test output."""
