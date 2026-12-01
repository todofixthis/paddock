import fcntl
import json
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from paddock.agents.omnigent.api import Login, OmnigentApi
from paddock.agents.state import HostState
from paddock.config.errors import PaddockEnvironmentError


class OmnigentAccount:
    """The one non-admin account every Omnigent client logs in as (ADR 027).

    Paddock creates the account through the server's admin and keeps its
    password in ``account.json`` in the state directory. The admin is used
    only when the server refuses the account's login, to create the
    account or reset its password; a reset signs out every running
    client, so nothing but a refusal (401) leads there. A server error or
    no answer raises from the API and changes nothing.
    """

    # The account's name on the server.
    USERNAME = "paddock"

    def __init__(
        self,
        api: OmnigentApi,
        state_dir: Path,
        admin_username: str,
        admin_password: str,
    ) -> None:
        """Initialises the account.

        Args:
            api: The server's account routes.
            state_dir: The directory holding the password file and its
                lock, which exists.
            admin_username: The server's admin account.
            admin_password: Its password: the server's minted secret.
        """
        self._api = api
        self._password_path = state_dir / "account.json"
        self._lock_path = state_dir / "account.lock"
        self._admin_username = admin_username
        self._admin_password = admin_password

    def login(self) -> Login:
        """Log in as the account, creating or resetting it if refused.

        The first attempt takes no lock. After a refusal, or with no
        password stored, the rest runs under one lock on the host, and
        starts by reading the file and logging in again: another run may
        have created or reset the account while this one waited.

        Returns:
            The account's login.

        Raises:
            PaddockEnvironmentError: If the server refuses the admin too,
                gives an answer other than a login or a refusal, or gives
                none.
        """
        login = self._login_with_stored_password()
        if login is not None:
            return login
        with self._locked():
            login = self._login_with_stored_password()
            if login is not None:
                return login
            return self._login_through_admin()

    def _login_with_stored_password(self) -> Login | None:
        """Log in with the password on file, if there is one that works."""
        password = self._read_password()
        if password is None:
            return None
        return self._api.login(self.USERNAME, password)

    def _login_through_admin(self) -> Login:
        """Create the account or reset its password, store it, and log in."""
        admin = self._api.login(self._admin_username, self._admin_password)
        if admin is None:
            raise PaddockEnvironmentError(
                f"[agent.server] paddock cannot sign in to the Omnigent "
                f'server as its "{self.USERNAME}" account, and cannot repair '
                f"the account: the server was recreated since its data was "
                f"made, so paddock no longer holds its admin password. "
                f"Remove the server and its data, then run again: docker rm -f "
                f"paddock-server-omnigent && docker volume rm "
                f"paddock-server-omnigent-data"
            )
        # Listed first, so that no invite is minted and left unredeemed:
        # the server cannot revoke one.
        if self.USERNAME in self._api.list_usernames(admin.token):
            password = self._api.reset_password(admin.token, self.USERNAME)
        else:
            password = secrets.token_urlsafe(32)
            invite = self._api.invite(admin.token)
            if not self._api.register(invite, self.USERNAME, password):
                raise PaddockEnvironmentError(
                    f'[agent.server] The Omnigent server\'s "{self.USERNAME}" '
                    f"account was created by something else while paddock "
                    f"was creating it. Run again."
                )
        self._write_password(password)
        login = self._api.login(self.USERNAME, password)
        if login is None:
            raise PaddockEnvironmentError(
                f"[agent.server] The Omnigent server refused the password "
                f'it had just accepted for its "{self.USERNAME}" account. '
                f"Run again."
            )
        return login

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Hold the host's one lock on the account for the block."""
        with self._lock_path.open("w") as lock:
            # Blocks until no other paddock holds it. Closing the file
            # releases it, as does the death of the process.
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _read_password(self) -> str | None:
        """Return the stored password, or ``None`` if none is usable.

        A missing file, one that is not JSON, and one that is not this
        account's record are all no password: the admin path then
        replaces the file.
        """
        try:
            record = json.loads(self._password_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict) or record.get("username") != self.USERNAME:
            return None
        password = record.get("password")
        return password if isinstance(password, str) else None

    def _write_password(self, password: str) -> None:
        """Store the account's password in a file only the user can read."""
        HostState.write_private(
            self._password_path,
            json.dumps({"password": password, "username": self.USERNAME}),
        )
