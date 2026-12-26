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
    no answer raises from the API and changes nothing, and so does a
    password file that cannot be read or replaced: a reset whose password
    cannot be stored would be made again by every run after it.
    """

    # The account's name on the server.
    USERNAME = "paddock"

    # What the password file holds where it had nothing worth keeping
    # while the admin path shows that it can be replaced. It is not this
    # account's record, so no run reads a password from it.
    PLACEHOLDER = "{}"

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
                none; or if a password the server has just set cannot be
                stored.
            OSError: If the password file cannot be read or replaced.
                Nothing on the server has changed.
        """
        login = self.login_with_stored_password()
        if login is not None:
            return login
        with self._locked():
            login = self.login_with_stored_password()
            if login is not None:
                return login
            return self._login_through_admin()

    def login_with_stored_password(self, *, issue_refresh: bool = True) -> Login | None:
        """Log in with the password on file, if there is one that works.

        Unlike :meth:`login`, it never uses the admin, and so changes
        nothing on the server when the login is refused.

        Args:
            issue_refresh: Whether to ask for a refresh token; see
                :meth:`OmnigentApi.login`.

        Returns:
            The login, or ``None`` if no password is stored or the server
            refuses the one that is.

        Raises:
            PaddockEnvironmentError: If the server gives an answer other
                than a login or a refusal, or gives none.
            OSError: If the password file exists and cannot be read.
        """
        password = self._read_password()
        if password is None:
            return None
        return self._api.login(self.USERNAME, password, issue_refresh=issue_refresh)

    def _login_through_admin(self) -> Login:
        """Create the account or reset its password, store it, and log in."""
        # The admin's token is used for this repair alone, so no refresh
        # grant is asked for: one would outlive it by up to thirty days.
        admin = self._api.login(
            self._admin_username, self._admin_password, issue_refresh=False
        )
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
        exists = self.USERNAME in self._api.list_usernames(admin.token)
        self._prove_password_can_be_stored()
        if exists:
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
        try:
            self._write_password(password)
        except OSError as error:
            raise PaddockEnvironmentError(
                f"[agent.server] paddock changed the password of the Omnigent "
                f'server\'s "{self.USERNAME}" account but could not store it '
                f"in {self._password_path}: {error.strerror or error}. Once "
                f"paddock can write to {self._password_path.parent}, running "
                f"again will reset the password again, which signs out every "
                f"running client."
            ) from error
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
        replaces the file. Any other failure to read it raises, since a
        file that is there but unreadable may hold a password that works.

        Raises:
            OSError: If the file exists and cannot be read.
        """
        try:
            record = json.loads(self._password_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None
        if not isinstance(record, dict) or record.get("username") != self.USERNAME:
            return None
        password = record.get("password")
        return password if isinstance(password, str) else None

    def _prove_password_can_be_stored(self) -> None:
        """Replace the password file with itself, raising if that fails.

        Run before the server is asked to set a password, so that none is
        set which cannot then be stored. The file keeps its content: the
        password in it may be another server's. Where it has none that
        can be kept, it is given the placeholder.

        Raises:
            OSError: If the file cannot be read or replaced.
        """
        try:
            content = self._password_path.read_text(encoding="utf-8")
        except (FileNotFoundError, ValueError):
            content = self.PLACEHOLDER
        HostState.write_private(self._password_path, content)

    def _write_password(self, password: str) -> None:
        """Store the account's password in a file only the user can read."""
        HostState.write_private(
            self._password_path,
            json.dumps({"password": password, "username": self.USERNAME}),
        )
