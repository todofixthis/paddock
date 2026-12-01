import fcntl
import json
import os
import socket
import stat
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from paddock.agents.omnigent.account import OmnigentAccount
from paddock.agents.omnigent.api import Login, OmnigentApi
from paddock.config.errors import PaddockEnvironmentError

from .conftest import ADMIN_PASSWORD, ADMIN_USERNAME
from .omnigent_fake import OmnigentFake

# A password stored for the ``paddock`` account, which no message may repeat.
STORED_PASSWORD = "stored-password-never-shown"


def _account(
    omnigent: OmnigentFake, state_dir: Path, admin_password: str = ADMIN_PASSWORD
) -> OmnigentAccount:
    """An account manager for the fake server, keeping its file in a directory."""
    return OmnigentAccount(
        OmnigentApi(omnigent.url), state_dir, ADMIN_USERNAME, admin_password
    )


def _store(state_dir: Path, password: str) -> None:
    """Write the password file as an earlier run would have left it."""
    (state_dir / "account.json").write_text(
        json.dumps({"password": password, "username": "paddock"})
    )


def _stored(state_dir: Path) -> dict[str, str]:
    """The password file's content."""
    content: dict[str, str] = json.loads((state_dir / "account.json").read_text())
    return content


def _logins(omnigent: OmnigentFake) -> list[str]:
    """The username of each login request the server received, in order."""
    return [
        r["body"]["username"] for r in omnigent.requests if r["path"] == "/auth/login"
    ]


def _assert_works(omnigent: OmnigentFake, login: Login) -> None:
    """Check the server would accept a login's token as the paddock account's."""
    assert omnigent.tokens[login.token] == "paddock"
    assert login.user_id == "paddock"


def test_a_stored_password_logs_in_without_the_admin(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """With a good password on file, one login is the only request made."""
    omnigent.add_account("paddock", STORED_PASSWORD)
    _store(tmp_path, STORED_PASSWORD)
    login = _account(omnigent, tmp_path).login()
    _assert_works(omnigent, login)
    assert omnigent.paths() == ["POST /auth/login"]


def test_a_first_run_creates_the_account_and_stores_its_password(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """With no file and no account, one invite is redeemed and the password kept."""
    login = _account(omnigent, tmp_path).login()
    _assert_works(omnigent, login)
    assert omnigent.invites_minted == 1
    assert omnigent.invites == set()
    assert omnigent.resets == []
    stored = _stored(tmp_path)
    assert stored == {
        "password": omnigent.accounts["paddock"]["password"],
        "username": "paddock",
    }
    assert len(stored["password"]) >= 32


def test_the_created_account_is_not_an_admin(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """The account clients share cannot use the admin's routes."""
    _account(omnigent, tmp_path).login()
    assert omnigent.accounts["paddock"]["is_admin"] is False


def test_a_refused_stored_password_is_reset_through_the_admin(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """A stale file leads to one reset, and the server's new password is stored."""
    omnigent.add_account("paddock", "the-servers-own-password")
    _store(tmp_path, STORED_PASSWORD)
    login = _account(omnigent, tmp_path).login()
    _assert_works(omnigent, login)
    assert omnigent.resets == ["paddock"]
    assert omnigent.invites_minted == 0
    assert _stored(tmp_path)["password"] == omnigent.accounts["paddock"]["password"]


def test_a_lost_file_is_recovered_by_a_reset_not_an_invite(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """With the account listed and no file, no invite is left unredeemed."""
    omnigent.add_account("paddock", "the-servers-own-password")
    login = _account(omnigent, tmp_path).login()
    _assert_works(omnigent, login)
    assert omnigent.resets == ["paddock"]
    assert omnigent.invites_minted == 0


@pytest.mark.parametrize(
    "content",
    ["not json", "[]", '{"username": "paddock"}', '{"username": "x", "password": "y"}'],
)
def test_an_unreadable_file_counts_as_no_file(
    omnigent: OmnigentFake, tmp_path: Path, content: str
) -> None:
    """A file that is not paddock's own record is replaced, not a crash."""
    (tmp_path / "account.json").write_text(content)
    login = _account(omnigent, tmp_path).login()
    _assert_works(omnigent, login)
    assert _stored(tmp_path)["username"] == "paddock"


def test_a_refused_admin_stops_the_run_with_the_recovery(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """When the minted secret is refused too, the message says what to remove."""
    omnigent.add_account("paddock", "the-servers-own-password")
    _store(tmp_path, STORED_PASSWORD)
    with pytest.raises(PaddockEnvironmentError) as exc:
        _account(omnigent, tmp_path, admin_password="not-the-admins").login()
    assert str(exc.value) == (
        "[agent.server] paddock cannot sign in to the Omnigent server as its "
        '"paddock" account, and cannot repair the account: the server was '
        "recreated since its data was made, so paddock no longer holds its "
        "admin password. Remove the server and its data, then run again: "
        "docker rm -f paddock-server-omnigent && "
        "docker volume rm paddock-server-omnigent-data"
    )
    assert omnigent.resets == []
    assert _stored(tmp_path)["password"] == STORED_PASSWORD


def test_a_name_taken_during_registration_stops_the_run(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """A 409 from register raises, and no password that never took is stored."""
    omnigent.failures["POST /auth/register"] = 409
    with pytest.raises(PaddockEnvironmentError, match="paddock"):
        _account(omnigent, tmp_path).login()
    assert not (tmp_path / "account.json").exists()


@pytest.fixture
def open_umask() -> Iterator[None]:
    """A umask that masks nothing, restored when the test ends."""
    previous = os.umask(0)
    yield
    os.umask(previous)


@pytest.mark.usefixtures("open_umask")
def test_the_password_file_is_private_to_the_user(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """The file is 0600 under any umask, and no temporary copy is left beside it."""
    _account(omnigent, tmp_path).login()
    assert stat.S_IMODE((tmp_path / "account.json").stat().st_mode) == 0o600
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "account.json",
        "account.lock",
    ]


def test_a_server_error_on_the_first_login_resets_nothing(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """A 500 is not a refusal: the run stops before the admin is ever used."""
    omnigent.add_account("paddock", STORED_PASSWORD)
    _store(tmp_path, STORED_PASSWORD)
    omnigent.failures["POST /auth/login"] = 500
    with pytest.raises(PaddockEnvironmentError) as exc:
        _account(omnigent, tmp_path).login()
    assert STORED_PASSWORD not in str(exc.value)
    assert omnigent.paths() == ["POST /auth/login"]
    assert omnigent.resets == []
    assert _stored(tmp_path)["password"] == STORED_PASSWORD


def test_no_answer_on_the_first_login_stops_the_run(tmp_path: Path) -> None:
    """A server that gives no answer raises and leaves the file as it was."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    _store(tmp_path, STORED_PASSWORD)
    account = OmnigentAccount(
        OmnigentApi(f"http://127.0.0.1:{port}"),
        tmp_path,
        ADMIN_USERNAME,
        ADMIN_PASSWORD,
    )
    with pytest.raises(PaddockEnvironmentError) as exc:
        account.login()
    assert STORED_PASSWORD not in str(exc.value)
    assert ADMIN_PASSWORD not in str(exc.value)
    assert _stored(tmp_path)["password"] == STORED_PASSWORD


def test_a_server_error_from_the_admin_login_stores_nothing(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """A failure part-way through the admin path raises and writes no file."""
    omnigent.failures["GET /auth/users"] = 500
    with pytest.raises(PaddockEnvironmentError):
        _account(omnigent, tmp_path).login()
    assert not (tmp_path / "account.json").exists()
    assert omnigent.invites_minted == 0


def test_two_first_runs_at_once_create_one_account(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """Two concurrent logins mint one invite, and both end with a working login."""
    logins: list[Login] = []

    def run() -> None:
        logins.append(_account(omnigent, tmp_path).login())

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert len(logins) == 2
    for login in logins:
        _assert_works(omnigent, login)
    assert omnigent.invites_minted == 1
    assert omnigent.resets == []
    assert _logins(omnigent).count(ADMIN_USERNAME) == 1


def test_a_file_written_while_waiting_for_the_lock_is_used(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """A password another run stored during the wait logs in, with no reset."""
    omnigent.add_account("paddock", "written-by-the-other-run")
    _store(tmp_path, STORED_PASSWORD)
    logins: list[Login] = []

    def run() -> None:
        logins.append(_account(omnigent, tmp_path).login())

    thread = threading.Thread(target=run)
    with (tmp_path / "account.lock").open("w") as other_run:
        fcntl.flock(other_run, fcntl.LOCK_EX)
        thread.start()
        # The stale password's refusal is what sends the login to the lock.
        deadline = time.monotonic() + 5
        while not omnigent.paths() and time.monotonic() < deadline:
            time.sleep(0.01)
        _store(tmp_path, "written-by-the-other-run")
    thread.join(10)
    [login] = logins
    _assert_works(omnigent, login)
    assert _logins(omnigent) == ["paddock", "paddock"]
    assert omnigent.resets == []


def test_repr_does_not_show_the_admin_password(
    omnigent: OmnigentFake, tmp_path: Path
) -> None:
    """An account manager printed or logged by accident gives away no password."""
    assert ADMIN_PASSWORD not in repr(_account(omnigent, tmp_path))
