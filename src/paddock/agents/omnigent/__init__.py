"""The Omnigent client and its server (ADRs 027 and 030)."""

import os
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from paddock.agents import BaseAgent, FinishedRun
from paddock.agents.http import LoopbackClient
from paddock.agents.omnigent.account import OmnigentAccount
from paddock.agents.omnigent.api import OmnigentApi
from paddock.agents.omnigent.rundirs import (
    DockerMountCheck,
    HostIdentity,
    RunDirectories,
)
from paddock.agents.servers import BaseServer, Secret, ServerConnection
from paddock.agents.state import HostState
from paddock.config.errors import PaddockEnvironmentError
from paddock.config.filters import VolumeSpec

# The protocol name that pairs Omnigent's clients with its server.
OMNIGENT_PROTOCOL = "omnigent"

# The server's admin account, named here so that it does not depend on the
# image's user. Only paddock uses it, from the host.
OMNIGENT_ADMIN_USERNAME = "paddock-admin"

# Where a client's container has Claude Code's config volume, and so where
# ``CLAUDE_CONFIG_DIR`` points.
CLAUDE_CONFIG_DIR = "/root/.claude"

# Where a client's container has the setup config every client shares, and
# so where the variable of the same name points.
OMNIGENT_CONFIG_HOME = "/root/.omnigent-config"

# ``omnigent claude``'s flags that name the conversation to resume. Only the
# long ones take a value after ``=``: Omnigent reads ``-r=<id>`` as ``=<id>``.
_RESUME_FLAGS = frozenset({"--resume", "--session", "-r"})
_RESUME_FLAG_PREFIXES = ("--resume=", "--session=")


class OmnigentClaudeAgent(BaseAgent):
    """Omnigent's client running Claude Code as its harness (ADR 027).

    The container holds the project, the model's credentials and every
    process the agent starts. It logs in to the server as the one shared
    ``paddock`` account, with a token :meth:`prepare_run` writes on the
    host: ``omnigent claude`` takes that credential from a file only.

    Every client shares the config ``omnigent setup`` writes, and each is
    an Omnigent host of its own, named by its run directory (ADR 030).
    """

    AGENT_KEY = "omnigent-claude"
    DEFAULT_SERVER = "omnigent"
    PROTOCOL = OMNIGENT_PROTOCOL

    # The name under the state directory of this agent's host state.
    STATE_NAME = "omnigent"

    # Seconds each request of the resume lookup may take. It is shorter than
    # the limit for preparing a run, which cannot start without its answer:
    # by the lookup the client has exited, and the user waits only for a hint.
    RESUME_LOOKUP_TIMEOUT = 2.0

    def __init__(self, is_mounted: Callable[[Path], bool] | None = None) -> None:
        """Initialises the client.

        Args:
            is_mounted: Says whether a running container mounts a host
                directory. Defaults to asking Docker; the registry builds
                the client with no arguments, and so with that default.
        """
        self._is_mounted = is_mounted or DockerMountCheck()
        # Each holds the lock on a run directory this client was given,
        # and is kept so that the lock lasts until paddock exits.
        self._run_directories: list[RunDirectories] = []
        # The Omnigent host this run is; ``None`` until ``prepare_run``.
        self._identity: HostIdentity | None = None

    def get_command(self) -> list[str]:
        """Name the harness too, so that ``--server`` follows it.

        Server arguments are placed straight after the command, and
        Omnigent accepts ``--server`` only after the subcommand.
        """
        return ["omnigent", "claude"]

    def get_volumes(self) -> dict[str, VolumeSpec]:
        """Mount nothing: the host's Claude Code config is not used."""
        return {}

    def get_scratch_volumes(self, image: str) -> dict[str, VolumeSpec]:
        """Keep Claude Code's config, and its sign-in, in one named volume.

        One volume whatever the image and whatever the project, so every
        project's client reads and writes the same config (ADR 027).
        """
        return {"paddock-client-claude-config": VolumeSpec(CLAUDE_CONFIG_DIR, "rw")}

    def get_build_args(self) -> dict[str, str]:
        return {"AGENT": self.AGENT_KEY}

    def get_server_args(self, connection: ServerConnection) -> list[str]:
        """Name the server by flag, under the URL the token file is keyed by."""
        return ["--server", connection.container_url]

    def get_server_env(self, connection: ServerConnection) -> dict[str, str | Secret]:
        """Point the client at its config and name the host it is.

        The keyring is off so that Omnigent keeps its secrets in the shared
        config directory. The host's ID and name are left out until
        :meth:`prepare_run` has chosen them, as on a dry run: they go
        together, since Omnigent refuses to start with one alone.

        Nothing here is secret: the client's credential for the server is
        the token file, and the admin password never reaches a client.
        """
        environment: dict[str, str | Secret] = {
            "CLAUDE_CONFIG_DIR": CLAUDE_CONFIG_DIR,
            "OMNIGENT_CONFIG_HOME": OMNIGENT_CONFIG_HOME,
            "OMNIGENT_DISABLE_KEYRING": "1",
            "OMNIGENT_NO_UPDATE_CHECK": "1",
        }
        if self._identity is not None:
            environment["OMNIGENT_HOST_ID"] = self._identity.host_id
            environment["OMNIGENT_HOST_NAME"] = self._identity.name
        return environment

    def prepare_run(
        self, connection: ServerConnection, workdir: Path
    ) -> dict[str, VolumeSpec]:
        """Log in as the shared account and give the run its directories.

        The login may create the account or reset its password through
        the admin, whose password is the connection's secret. Of paddock's
        files, the run directory holds only the token file, and the shared
        config directory none.

        Args:
            connection: The Omnigent server's address and secret.
            workdir: The run's resolved working directory; unused, since
                every project shares one account.

        Returns:
            The run directory, mounted at the client's ``~/.omnigent``,
            then the config directory every client shares.

        Raises:
            PaddockEnvironmentError: If the server refuses paddock, gives
                no answer, Docker cannot say which directories are in use,
                or the state directory cannot be written.
        """
        try:
            return self._prepare(connection)
        except OSError as error:
            raise PaddockEnvironmentError(
                f"[agent.server] paddock cannot use its state directory under "
                f"{HostState.home(os.environ)}: {error.strerror or error}"
            ) from error

    def _prepare(self, connection: ServerConnection) -> dict[str, VolumeSpec]:
        """Do the work of :meth:`prepare_run`, letting file errors escape."""
        # The real path, so that the path given to ``docker run`` is the
        # one the mounted-check asks about: it compares a container's
        # binds with the directory by exact spelling only.
        state_dir = HostState.directory(self.STATE_NAME, os.environ).resolve()
        api = OmnigentApi(connection.host_url)
        login = self._account(api, state_dir, connection).login()
        run_directories = RunDirectories(state_dir, self._is_real_path_mounted)
        self._run_directories.append(run_directories)
        directory = run_directories.take()
        # The path before it is resolved: where ``runs/1`` is a symbolic
        # link, the identity is still that of ``runs/1``.
        self._identity = RunDirectories.identity(directory)
        run_dir = directory.resolve()
        RunDirectories.write_token(
            run_dir, connection.container_url, login, time.time()
        )
        shared_config = run_directories.shared_config().resolve()
        return {
            str(run_dir): VolumeSpec("/root/.omnigent", "rw"),
            str(shared_config): VolumeSpec(OMNIGENT_CONFIG_HOME, "rw"),
        }

    @staticmethod
    def _account(
        api: OmnigentApi, state_dir: Path, connection: ServerConnection
    ) -> OmnigentAccount:
        """The shared account on the server a run is connected to."""
        return OmnigentAccount(
            api, state_dir, OMNIGENT_ADMIN_USERNAME, connection.secret
        )

    def get_resume_args(self, run: FinishedRun) -> list[str] | None:
        """Name the conversation the run used, by asking the server (ADR 030).

        ``omnigent claude`` takes no ID chosen before the run. So where the
        user's arguments name no conversation, the run's is the only one
        created since it started that the server lists under its host.

        Args:
            run: The finished run.

        Returns:
            ``["--resume", <conversation ID>]``, or ``None`` when no one
            conversation can be named, or the server or paddock's state
            directory cannot be used.
        """
        if self._identity is None or run.connection is None:
            return None
        named_ids = self._find_named_sessions(run.agent_args)
        if named_ids and (len(named_ids) > 1 or not named_ids[0]):
            return None
        try:
            session_id = self._find_session_id(
                run.connection,
                named_ids[0] if named_ids else None,
                self._identity.host_id,
                # The server's times are whole seconds.
                int(run.started_at),
            )
        except (PaddockEnvironmentError, OSError):
            return None
        return None if session_id is None else ["--resume", session_id]

    @staticmethod
    def _find_named_sessions(agent_args: Sequence[str]) -> list[str]:
        """List the value of each resume flag Omnigent itself would read.

        Args:
            agent_args: The configured ``extra_args`` and the user's own
                arguments. Omnigent hands those after a bare ``--`` to
                Claude Code, so they are not read.

        Returns:
            One value per flag, unchecked, and empty for a flag without
            one, which opens Omnigent's picker.
        """
        named_ids: list[str] = []
        own_args = list(agent_args)
        if "--" in own_args:
            own_args = own_args[: own_args.index("--")]
        for arg, next_arg in zip(own_args, [*own_args, ""][1:], strict=True):
            if arg in _RESUME_FLAGS:
                named_ids.append("" if next_arg.startswith("-") else next_arg)
            elif arg.startswith(_RESUME_FLAG_PREFIXES):
                named_ids.append(arg.partition("=")[2])
            elif arg.startswith("-r"):
                # Text attached to ``-r`` is left unread, as if no value.
                named_ids.append("")
        return named_ids

    def _find_session_id(
        self,
        connection: ServerConnection,
        named_id: str | None,
        host_id: str,
        started_at: int,
    ) -> str | None:
        """Ask the server for the ID of the conversation a run used.

        It logs in afresh, since the run's own token may have expired, and
        with the stored password only: a repair through the admin would
        sign out every running client, which no hint is worth.

        Args:
            connection: The run's server.
            named_id: The ID the user's arguments name, if they do.
            host_id: The run's host.
            started_at: The Unix time, in whole seconds, the run started.

        Returns:
            The ID, or ``None`` when the login is refused, the server lacks
            the named conversation, or not exactly one is the run's.

        Raises:
            PaddockEnvironmentError: If the server gives no usable answer.
            OSError: If paddock's state directory cannot be used.
        """
        api = OmnigentApi(connection.host_url, timeout=self.RESUME_LOOKUP_TIMEOUT)
        state_dir = HostState.directory(self.STATE_NAME, os.environ)
        account = self._account(api, state_dir, connection)
        login = account.login_with_stored_password(issue_refresh=False)
        if login is None:
            return None
        if named_id is not None:
            session = api.get_session(login.token, named_id)
            return None if session is None else session.id
        new_ids = [
            session.id
            for session in api.list_sessions(login.token)
            if session.host_id == host_id
            and session.created_at >= started_at
            and not session.cleared
        ]
        return new_ids[0] if len(new_ids) == 1 else None

    def _is_real_path_mounted(self, directory: Path) -> bool:
        """Ask the mounted-check about a directory under its real path.

        A run directory that is itself a symbolic link is mounted, and so
        must be asked about, by what it points to.
        """
        return self._is_mounted(directory.resolve())


class OmnigentServer(BaseServer):
    """Omnigent's server, which only coordinates its clients (ADR 027).

    It runs no tools and needs nothing of the user's, so it runs the
    published image, pinned to the release the client image installs.
    """

    SERVER_KEY = "omnigent"
    PROTOCOL = OMNIGENT_PROTOCOL
    CONTAINER_PORT = 8000
    # Renovate bumps this tag as the omnigent PyPI release the client image
    # installs, so both take one version and one wait (ADR 028).
    # renovate: datasource=pypi depName=omnigent
    DEFAULT_IMAGE = "ghcr.io/omnigent-ai/omnigent-server:v0.26.0"

    # Seconds one readiness probe may take before it counts as not ready.
    READY_TIMEOUT = 2.0

    def get_command(self) -> list[str]:
        """Give no command, so that the image's own starts the server."""
        return []

    def get_scratch_volumes(self) -> dict[str, VolumeSpec]:
        """Keep the database, and so the accounts, out of the container."""
        return {"paddock-server-omnigent-data": VolumeSpec("/data", "rw")}

    def get_env(self, secret: str) -> dict[str, str | Secret]:
        """Make the minted secret the password of a named admin account.

        Without an initial admin password the first caller to reach the
        server's set-up route becomes its admin. The server applies the
        password only when no admin exists, so a container recreated on
        an existing volume keeps the first container's.
        """
        return {
            "DATABASE_URL": "sqlite:////data/omnigent.db",
            "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD": secret,
            "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": OMNIGENT_ADMIN_USERNAME,
        }

    def is_ready(self, connection: ServerConnection) -> bool:
        """Report whether ``GET /health`` answers 200.

        The route needs no credential, so none is sent. No answer and any
        other status are both not ready, never an error.
        """
        client = LoopbackClient(self.READY_TIMEOUT)
        try:
            status, _ = client.request("GET", f"{connection.host_url}/health")
        except PaddockEnvironmentError:
            # A server still starting refuses connections.
            return False
        return status == 200
