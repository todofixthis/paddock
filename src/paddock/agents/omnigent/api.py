import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from paddock.agents.http import LoopbackClient
from paddock.config.errors import PaddockEnvironmentError


@dataclass(frozen=True)
class Login:
    """What a successful login to the Omnigent server gave.

    Neither token appears in the ``repr``, so one logged or printed by
    accident gives away no credential.
    """

    # The session token, sent as ``Authorization: Bearer``.
    token: str = field(repr=False)
    # The account's id, which on this server is its username.
    user_id: str
    # Seconds from the login until the token expires.
    expires_in: int
    # The grant a client renews the token with. ``None`` where the server
    # issued none, which it does rather than fail the login.
    refresh_token: str | None = field(repr=False)


@dataclass(frozen=True)
class Session:
    """One conversation on the Omnigent server."""

    id: str
    # The host that last ran it, which a resume from another host can change.
    # ``None`` where the server records no host for it.
    host_id: str | None
    # Unix time, in whole seconds, by the server's clock.
    created_at: int
    # Whether Claude Code's ``/clear`` replaced it with a new conversation.
    cleared: bool


class OmnigentApi:
    """The account and session routes of an Omnigent server, called from the host.

    A status a method does not name as an answer raises
    ``PaddockEnvironmentError`` with the route and the status only: never
    anything from the request or the reply, either of which can hold a
    password, a token or an invite.
    """

    # Seconds one request may take, unless the caller sets its own limit.
    DEFAULT_TIMEOUT = 10.0

    # The label tying a conversation to its Claude Code, and how the value
    # ends once ``/clear`` has moved that Claude Code to a new conversation.
    BRIDGE_LABEL = "omnigent.claude_native.bridge_id"
    CLEARED_SUFFIX = "-cleared"

    def __init__(self, base_url: str, *, timeout: float = DEFAULT_TIMEOUT) -> None:
        """Initialises the API.

        Args:
            base_url: The server's URL as the host reaches it.
            timeout: Seconds one request may take before it fails.
        """
        self._base_url = base_url.rstrip("/")
        self._client = LoopbackClient(timeout)

    def login(
        self, username: str, password: str, *, issue_refresh: bool = True
    ) -> Login | None:
        """Log in, asking for a refresh token too unless told not to.

        Args:
            username: The account's name.
            password: Its password.
            issue_refresh: Whether to ask for a refresh token, which the
                server keeps a grant for, good for up to thirty days.
                Pass ``False`` for a login whose token is used at once
                and thrown away.

        Returns:
            The login, or ``None`` if the server refused it (401), which
            it does for an unknown user and a wrong password alike.

        Raises:
            PaddockEnvironmentError: On any other status, a reply of the
                wrong shape, or no answer.
        """
        route = "POST /auth/login"
        status, reply = self._client.request(
            "POST",
            f"{self._base_url}/auth/login",
            json={
                "issue_refresh": issue_refresh,
                "password": password,
                "username": username,
            },
        )
        if status == 401:
            return None
        self._expect_ok(route, status)
        user = self._field(route, reply, "user", dict)
        refresh_token = reply.get("refresh_token")
        if refresh_token is not None and not isinstance(refresh_token, str):
            raise self._unexpected_reply(route)
        return Login(
            token=self._field(route, reply, "token", str),
            user_id=self._field(route, user, "id", str),
            expires_in=self._field(route, reply, "expires_in", int),
            refresh_token=refresh_token,
        )

    def list_usernames(self, admin_token: str) -> list[str]:
        """List every account's username.

        Args:
            admin_token: An admin's login token.

        Returns:
            The usernames, in the server's order.

        Raises:
            PaddockEnvironmentError: On any status but 200, a reply of the
                wrong shape, or no answer.
        """
        route = "GET /auth/users"
        status, reply = self._client.request(
            "GET", f"{self._base_url}/auth/users", headers=self._bearer(admin_token)
        )
        self._expect_ok(route, status)
        users = self._field(route, reply, "users", list)
        return [self._field(route, user, "id", str) for user in users]

    def invite(self, admin_token: str) -> str:
        """Mint an invite for one non-admin account.

        The server has no route to revoke one, so mint it only when it is
        about to be redeemed.

        Args:
            admin_token: An admin's login token.

        Returns:
            The invite.

        Raises:
            PaddockEnvironmentError: On any status but 200, a reply of the
                wrong shape, or no answer.
        """
        route = "POST /auth/invite"
        status, reply = self._client.request(
            "POST",
            f"{self._base_url}/auth/invite",
            json={"is_admin": False},
            headers=self._bearer(admin_token),
        )
        self._expect_ok(route, status)
        invite: str = self._field(route, reply, "token", str)
        return invite

    def register(self, invite: str, username: str, password: str) -> bool:
        """Create an account by redeeming an invite.

        Args:
            invite: An unredeemed invite.
            username: The new account's name.
            password: Its password, of 8 to 1024 characters.

        Returns:
            ``False`` if the name is taken (409), which leaves the invite
            unspent unless another caller took the name at that moment;
            ``True`` once the account exists.

        Raises:
            PaddockEnvironmentError: On any other status, or no answer.
        """
        status, _ = self._client.request(
            "POST",
            f"{self._base_url}/auth/register",
            json={"invite": invite, "password": password, "username": username},
        )
        if status == 409:
            return False
        self._expect_ok("POST /auth/register", status)
        return True

    def reset_password(self, admin_token: str, username: str) -> str:
        """Have the server choose a new password for an account.

        The reset signs out every client of that account.

        Args:
            admin_token: An admin's login token.
            username: The account to reset.

        Returns:
            The new password.

        Raises:
            PaddockEnvironmentError: On any status but 200, a reply of the
                wrong shape, or no answer.
        """
        # Names the route's shape: the error carries nothing a caller gave.
        route = "POST /auth/users/<username>/reset"
        status, reply = self._client.request(
            "POST",
            f"{self._base_url}/auth/users/"
            f"{urllib.parse.quote(username, safe='')}/reset",
            headers=self._bearer(admin_token),
        )
        self._expect_ok(route, status)
        new_password: str = self._field(route, reply, "new_password", str)
        return new_password

    def list_sessions(self, token: str) -> list[Session]:
        """List the account's newest thousand conversations.

        Args:
            token: The account's login token.

        Returns:
            The conversations, newest first.

        Raises:
            PaddockEnvironmentError: On any status but 200, a reply of the
                wrong shape, or no answer.
        """
        route = "GET /v1/sessions"
        query = "limit=1000&order=desc&sort_by=created_at"
        status, reply = self._client.request(
            "GET",
            f"{self._base_url}/v1/sessions?{query}",
            headers=self._bearer(token),
        )
        self._expect_ok(route, status)
        rows = self._field(route, reply, "data", list)
        return [self._session(route, row) for row in rows]

    def get_session(self, token: str, session_id: str) -> Session | None:
        """Look one conversation up by its ID.

        Args:
            token: The account's login token.
            session_id: The ID, which may be anything a user typed.

        Returns:
            The conversation, or ``None`` if the server has none by that
            ID (404).

        Raises:
            PaddockEnvironmentError: On any other status, a reply of the
                wrong shape, or no answer.
        """
        route = "GET /v1/sessions/<id>"
        # Unless told otherwise, the server sends the whole transcript.
        query = (
            "include_items=false&include_liveness=false"
            "&include_live_status=false&include_usage=false"
        )
        # Python holds a byte of an argument that is not UTF-8 as a
        # surrogate. It is sent as that byte, for the server to judge.
        quoted_id = urllib.parse.quote(session_id, safe="", errors="surrogateescape")
        status, reply = self._client.request(
            "GET",
            f"{self._base_url}/v1/sessions/{quoted_id}?{query}",
            headers=self._bearer(token),
        )
        if status == 404:
            return None
        self._expect_ok(route, status)
        return self._session(route, reply)

    @classmethod
    def _session(cls, route: str, row: Any) -> Session:
        """Read one conversation from a reply, raising unless it is one."""
        session_id = cls._field(route, row, "id", str)
        host_id = row.get("host_id")
        labels = row.get("labels") or {}
        if not isinstance(host_id, str | None) or not isinstance(labels, dict):
            raise cls._unexpected_reply(route)
        return Session(
            id=session_id,
            host_id=host_id,
            created_at=cls._field(route, row, "created_at", int),
            cleared=str(labels.get(cls.BRIDGE_LABEL)).endswith(cls.CLEARED_SUFFIX),
        )

    @staticmethod
    def _bearer(token: str) -> dict[str, str]:
        """The header that presents a login token."""
        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    def _expect_ok(route: str, status: int) -> None:
        """Raise unless the server answered 200."""
        if status != 200:
            raise PaddockEnvironmentError(
                f"[agent.server] The Omnigent server answered {route} with "
                f"status {status}."
            )

    @classmethod
    def _field(cls, route: str, reply: Any, name: str, kind: type) -> Any:
        """Return one field of a reply, raising unless it has the type."""
        value = reply.get(name) if isinstance(reply, dict) else None
        # ``bool`` is an ``int``, and no field read here is a flag.
        if not isinstance(value, kind) or isinstance(value, bool):
            raise cls._unexpected_reply(route)
        return value

    @staticmethod
    def _unexpected_reply(route: str) -> PaddockEnvironmentError:
        """The error for a 200 whose body is not what the route returns."""
        return PaddockEnvironmentError(
            f"[agent.server] The Omnigent server answered {route} with a "
            f"reply paddock does not understand."
        )
