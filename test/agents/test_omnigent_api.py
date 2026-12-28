import socket

import pytest

from paddock.agents.omnigent.api import Login, OmnigentApi, Session
from paddock.config.errors import PaddockEnvironmentError

from .conftest import ADMIN_PASSWORD, ADMIN_USERNAME
from .omnigent_fake import EXPIRES_IN, OmnigentFake

# Values no error message or repr may repeat.
ACCOUNT_PASSWORD = "account-password-never-shown"
REPLY_SECRET = "reply-never-shown"


def _admin_token(omnigent: OmnigentFake) -> str:
    """Log in as the fake's admin and return the token."""
    login = OmnigentApi(omnigent.url).login(ADMIN_USERNAME, ADMIN_PASSWORD)
    assert login is not None
    return login.token


def _assert_repeats_no_secret(error: PaddockEnvironmentError, *secrets: str) -> None:
    """Check an error's message holds none of the values given."""
    for secret in (ADMIN_PASSWORD, ACCOUNT_PASSWORD, REPLY_SECRET, *secrets):
        assert secret not in str(error)


def test_login_returns_the_token_and_who_it_is_for(omnigent: OmnigentFake) -> None:
    """A good login yields the token, the account's id, its life and a refresh."""
    login = OmnigentApi(omnigent.url).login(ADMIN_USERNAME, ADMIN_PASSWORD)
    assert login is not None
    assert omnigent.tokens[login.token] == ADMIN_USERNAME
    assert login.user_id == ADMIN_USERNAME
    assert login.expires_in == EXPIRES_IN
    assert login.refresh_token is not None
    assert login.refresh_token.startswith("refresh-")


def test_login_asks_for_a_refresh_token(omnigent: OmnigentFake) -> None:
    """The login request carries issue_refresh, without which none is issued."""
    OmnigentApi(omnigent.url).login(ADMIN_USERNAME, ADMIN_PASSWORD)
    [request] = omnigent.requests
    assert request["body"] == {
        "issue_refresh": True,
        "password": ADMIN_PASSWORD,
        "username": ADMIN_USERNAME,
    }


def test_login_can_decline_a_refresh_token(omnigent: OmnigentFake) -> None:
    """A login told not to ask sends the flag as false, and no grant is minted."""
    api = OmnigentApi(omnigent.url)
    login = api.login(ADMIN_USERNAME, ADMIN_PASSWORD, issue_refresh=False)
    assert login is not None
    assert login.refresh_token is None
    [request] = omnigent.requests
    assert request["body"]["issue_refresh"] is False
    assert omnigent.refresh_grants == []


def test_login_without_a_refresh_token_in_the_reply(omnigent: OmnigentFake) -> None:
    """A server that issued no refresh grant still logs in, with no refresh."""
    omnigent.issue_refresh = False
    login = OmnigentApi(omnigent.url).login(ADMIN_USERNAME, ADMIN_PASSWORD)
    assert login is not None
    assert login.refresh_token is None


@pytest.mark.parametrize(
    ("username", "password"),
    [(ADMIN_USERNAME, "wrong-password"), ("nobody", ADMIN_PASSWORD)],
)
def test_a_refused_login_is_none(
    omnigent: OmnigentFake, username: str, password: str
) -> None:
    """A 401, for a wrong password or an unknown user alike, is None, not an error."""
    assert OmnigentApi(omnigent.url).login(username, password) is None


def test_a_trailing_slash_on_the_base_url_is_ignored(omnigent: OmnigentFake) -> None:
    """A base URL ending in a slash reaches the same routes."""
    assert OmnigentApi(omnigent.url + "/").login(ADMIN_USERNAME, ADMIN_PASSWORD)
    assert omnigent.paths() == ["POST /auth/login"]


def test_login_repr_shows_neither_token() -> None:
    """A Login printed or logged by accident gives away no credential."""
    login = Login(
        token="token-never-shown",
        user_id="paddock",
        expires_in=60,
        refresh_token="refresh-never-shown",
    )
    assert "never-shown" not in repr(login)
    assert "paddock" in repr(login)


def test_list_usernames_names_every_account(omnigent: OmnigentFake) -> None:
    """The admin's list is each account's id, which is its username."""
    omnigent.add_account("paddock", ACCOUNT_PASSWORD)
    token = _admin_token(omnigent)
    assert sorted(OmnigentApi(omnigent.url).list_usernames(token)) == [
        "paddock",
        ADMIN_USERNAME,
    ]


def test_invite_mints_one_non_admin_invite(omnigent: OmnigentFake) -> None:
    """The invite returned is the one the server minted, for a non-admin."""
    invite = OmnigentApi(omnigent.url).invite(_admin_token(omnigent))
    assert omnigent.invites == {invite}
    assert omnigent.requests[-1]["body"] == {"is_admin": False}


def test_register_creates_the_account(omnigent: OmnigentFake) -> None:
    """Redeeming an invite creates an account that can then log in."""
    api = OmnigentApi(omnigent.url)
    invite = api.invite(_admin_token(omnigent))
    assert api.register(invite, "paddock", ACCOUNT_PASSWORD) is True
    assert omnigent.invites == set()
    assert api.login("paddock", ACCOUNT_PASSWORD) is not None


def test_register_reports_a_taken_name_and_keeps_the_invite(
    omnigent: OmnigentFake,
) -> None:
    """A 409 is False rather than an error, and the invite is left unspent."""
    omnigent.add_account("paddock", "another-password")
    api = OmnigentApi(omnigent.url)
    invite = api.invite(_admin_token(omnigent))
    assert api.register(invite, "paddock", ACCOUNT_PASSWORD) is False
    assert omnigent.invites == {invite}


def test_reset_password_returns_the_servers_new_password(
    omnigent: OmnigentFake,
) -> None:
    """The password the server chose is returned, and is the one that logs in."""
    omnigent.add_account("paddock", ACCOUNT_PASSWORD)
    api = OmnigentApi(omnigent.url)
    new_password = api.reset_password(_admin_token(omnigent), "paddock")
    assert omnigent.resets == ["paddock"]
    assert api.login("paddock", ACCOUNT_PASSWORD) is None
    assert api.login("paddock", new_password) is not None


def test_an_admin_route_without_an_admin_token_stops_the_run(
    omnigent: OmnigentFake,
) -> None:
    """A 403 on an admin route is an error naming the route and the status."""
    omnigent.add_account("paddock", ACCOUNT_PASSWORD)
    api = OmnigentApi(omnigent.url)
    login = api.login("paddock", ACCOUNT_PASSWORD)
    assert login is not None
    with pytest.raises(PaddockEnvironmentError) as exc:
        api.list_usernames(login.token)
    assert "GET /auth/users" in str(exc.value)
    assert "403" in str(exc.value)
    _assert_repeats_no_secret(exc.value, login.token)


def test_a_server_error_on_login_stops_the_run(omnigent: OmnigentFake) -> None:
    """A 500 is an error, never the None that means the login was refused."""
    omnigent.failures["POST /auth/login"] = 500
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).login(ADMIN_USERNAME, ADMIN_PASSWORD)
    assert "POST /auth/login" in str(exc.value)
    assert "500" in str(exc.value)
    _assert_repeats_no_secret(exc.value)


def test_an_unknown_invite_stops_the_run_without_quoting_it(
    omnigent: OmnigentFake,
) -> None:
    """A 400 from register is an error that repeats neither invite nor password."""
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).register(
            "invite-never-shown", "paddock", ACCOUNT_PASSWORD
        )
    assert "POST /auth/register" in str(exc.value)
    assert "400" in str(exc.value)
    _assert_repeats_no_secret(exc.value, "invite-never-shown")


def test_resetting_an_unknown_account_stops_the_run(omnigent: OmnigentFake) -> None:
    """A 404 from reset is an error naming the route's shape and the status."""
    token = _admin_token(omnigent)
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).reset_password(token, "nobody")
    assert "POST /auth/users/<username>/reset" in str(exc.value)
    assert "404" in str(exc.value)
    _assert_repeats_no_secret(exc.value, token)


@pytest.mark.parametrize(
    "reply",
    [
        None,
        [],
        {"token": REPLY_SECRET},
        {"token": REPLY_SECRET, "expires_in": "soon", "user": {"id": "paddock"}},
        {"token": REPLY_SECRET, "expires_in": 60, "user": {"id": 7}},
        {
            "token": REPLY_SECRET,
            "expires_in": 60,
            "user": {"id": "paddock"},
            "refresh_token": 7,
        },
    ],
)
def test_a_login_reply_of_the_wrong_shape_stops_the_run(
    omnigent: OmnigentFake, reply: object
) -> None:
    """A 200 missing a field paddock needs is an error that quotes no reply."""
    omnigent.replies["POST /auth/login"] = reply
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).login(ADMIN_USERNAME, ADMIN_PASSWORD)
    assert "POST /auth/login" in str(exc.value)
    _assert_repeats_no_secret(exc.value)


def test_a_user_list_of_the_wrong_shape_stops_the_run(omnigent: OmnigentFake) -> None:
    """A user list that is not a list of ids is an error, not an empty list."""
    token = _admin_token(omnigent)
    omnigent.replies["GET /auth/users"] = {"users": [{"name": "paddock"}]}
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).list_usernames(token)
    assert "GET /auth/users" in str(exc.value)


def test_a_request_fails_after_the_timeout_given() -> None:
    """A server that accepts and never answers holds a caller only so long."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        api = OmnigentApi(f"http://127.0.0.1:{sock.getsockname()[1]}", timeout=0.05)
        with pytest.raises(PaddockEnvironmentError, match="timed out"):
            api.login(ADMIN_USERNAME, ADMIN_PASSWORD)


def test_no_answer_stops_the_run() -> None:
    """Nothing listening is an error from the client, never a refused login."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(f"http://127.0.0.1:{port}").login(ADMIN_USERNAME, ADMIN_PASSWORD)
    _assert_repeats_no_secret(exc.value)


def test_list_sessions_returns_each_row(omnigent: OmnigentFake) -> None:
    """Every conversation comes back with its host and creation time, newest first."""
    omnigent.sessions = [
        {"id": "a" * 32, "host_id": "1" * 32, "created_at": 100},
        {"id": "b" * 32, "host_id": "2" * 32, "created_at": 200, "labels": {}},
    ]
    assert OmnigentApi(omnigent.url).list_sessions(_admin_token(omnigent)) == [
        Session(id="b" * 32, host_id="2" * 32, created_at=200, cleared=False),
        Session(id="a" * 32, host_id="1" * 32, created_at=100, cleared=False),
    ]


def test_list_sessions_asks_for_the_newest_thousand(omnigent: OmnigentFake) -> None:
    """The query is the server's largest page, newest first, with the token sent."""
    token = _admin_token(omnigent)
    OmnigentApi(omnigent.url).list_sessions(token)
    request = omnigent.requests[-1]
    assert request["path"] == "/v1/sessions"
    assert request["query"] == "limit=1000&order=desc&sort_by=created_at"
    assert request["headers"]["Authorization"] == f"Bearer {token}"


def test_list_sessions_accepts_a_row_without_a_host(omnigent: OmnigentFake) -> None:
    """A conversation no host runs has a null host, which is not a malformed row."""
    omnigent.sessions = [{"id": "a" * 32, "host_id": None, "created_at": 100}]
    [session] = OmnigentApi(omnigent.url).list_sessions(_admin_token(omnigent))
    assert session.host_id is None


@pytest.mark.parametrize(
    ("labels", "cleared"),
    [
        ({"omnigent.claude_native.bridge_id": "bridge-1-cleared"}, True),
        ({"omnigent.claude_native.bridge_id": "bridge-1"}, False),
        ({"another.label": "bridge-1-cleared"}, False),
        (None, False),
    ],
)
def test_list_sessions_marks_a_cleared_row(
    omnigent: OmnigentFake, labels: dict[str, str] | None, cleared: bool
) -> None:
    """Only a bridge label ending ``-cleared`` marks a conversation as cleared."""
    omnigent.sessions = [
        {"id": "a" * 32, "host_id": None, "created_at": 100, "labels": labels}
    ]
    [session] = OmnigentApi(omnigent.url).list_sessions(_admin_token(omnigent))
    assert session.cleared is cleared


@pytest.mark.parametrize(
    "reply",
    [
        None,
        [],
        {"data": {}},
        {"data": [REPLY_SECRET]},
        {"data": [{"host_id": None, "created_at": 100}]},
        {"data": [{"id": REPLY_SECRET, "host_id": 7, "created_at": 100}]},
        {"data": [{"id": REPLY_SECRET, "host_id": None, "created_at": "now"}]},
        {
            "data": [
                {"id": REPLY_SECRET, "host_id": None, "created_at": 1, "labels": [7]}
            ]
        },
    ],
)
def test_list_sessions_refuses_a_reply_of_the_wrong_shape(
    omnigent: OmnigentFake, reply: object
) -> None:
    """A 200 that is not a list of conversations is an error quoting no reply."""
    token = _admin_token(omnigent)
    omnigent.replies["GET /v1/sessions"] = reply
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).list_sessions(token)
    assert "GET /v1/sessions" in str(exc.value)
    _assert_repeats_no_secret(exc.value, token)


def test_list_sessions_without_a_valid_token_is_an_error(
    omnigent: OmnigentFake,
) -> None:
    """A 401 names the route and status, and is never an empty list."""
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).list_sessions("token-never-shown")
    assert "GET /v1/sessions" in str(exc.value)
    assert "401" in str(exc.value)
    _assert_repeats_no_secret(exc.value, "token-never-shown")


def test_get_session_returns_the_row(omnigent: OmnigentFake) -> None:
    """The conversation with the ID asked for comes back, not another one."""
    omnigent.sessions = [
        {"id": "a" * 32, "host_id": "1" * 32, "created_at": 100},
        {"id": "b" * 32, "host_id": "2" * 32, "created_at": 200},
    ]
    api = OmnigentApi(omnigent.url)
    assert api.get_session(_admin_token(omnigent), "a" * 32) == Session(
        id="a" * 32, host_id="1" * 32, created_at=100, cleared=False
    )


@pytest.mark.parametrize(
    "session_id",
    # The second is how Python reads an argument holding the byte 0xFF.
    ["a" * 32, "a\udcff"],
)
def test_get_session_returns_none_for_an_unknown_id(
    omnigent: OmnigentFake, session_id: str
) -> None:
    """A 404 is None, for an ID that is not valid UTF-8 as well."""
    api = OmnigentApi(omnigent.url)
    assert api.get_session(_admin_token(omnigent), session_id) is None
    assert omnigent.requests[-1]["path"].startswith("/v1/sessions/a")


def test_get_session_asks_for_no_transcript_and_quotes_the_id(
    omnigent: OmnigentFake,
) -> None:
    """An ID stays one path segment, and the reply leaves the transcript out."""
    omnigent.sessions = [{"id": "a/b", "host_id": None, "created_at": 100}]
    session = OmnigentApi(omnigent.url).get_session(_admin_token(omnigent), "a/b")
    assert session is not None
    assert session.id == "a/b"
    request = omnigent.requests[-1]
    assert request["path"] == "/v1/sessions/a%2Fb"
    assert request["query"] == (
        "include_items=false&include_liveness=false"
        "&include_live_status=false&include_usage=false"
    )


def test_get_session_stops_on_a_server_error(omnigent: OmnigentFake) -> None:
    """A 500 is an error naming the route's shape, never the None of a 404."""
    token = _admin_token(omnigent)
    omnigent.failures["GET /v1/sessions/id-never-shown"] = 500
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentApi(omnigent.url).get_session(token, "id-never-shown")
    assert "GET /v1/sessions/<id>" in str(exc.value)
    assert "500" in str(exc.value)
    _assert_repeats_no_secret(exc.value, token, "id-never-shown")
