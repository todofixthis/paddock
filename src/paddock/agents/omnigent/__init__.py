"""The Omnigent client and its server (ADR 027)."""

import os
import time
from collections.abc import Callable
from pathlib import Path

from paddock.agents import BaseAgent
from paddock.agents.http import LoopbackClient
from paddock.agents.omnigent.account import OmnigentAccount
from paddock.agents.omnigent.api import OmnigentApi
from paddock.agents.omnigent.rundirs import DockerMountCheck, RunDirectories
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


class OmnigentClaudeAgent(BaseAgent):
    """Omnigent's client running Claude Code as its harness (ADR 027).

    The container holds the project, the model's credentials and every
    process the agent starts. It logs in to the server as the one shared
    ``paddock`` account, with a token :meth:`prepare_run` writes on the
    host: ``omnigent claude`` takes that credential from a file only.
    """

    AGENT_KEY = "omnigent-claude"
    DEFAULT_SERVER = "omnigent"
    PROTOCOL = OMNIGENT_PROTOCOL

    # The name under the state directory of this agent's host state.
    STATE_NAME = "omnigent"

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
        """Point Claude Code at the config volume and stop update checks.

        Nothing here is secret: the client's credential for the server is
        the token file, and the admin password never reaches a client.
        """
        return {
            "CLAUDE_CONFIG_DIR": CLAUDE_CONFIG_DIR,
            "OMNIGENT_NO_UPDATE_CHECK": "1",
        }

    def prepare_run(
        self, connection: ServerConnection, workdir: Path
    ) -> dict[str, VolumeSpec]:
        """Log in as the shared account and give the run its own directory.

        The login may create the account or reset its password through
        the admin, whose password is the connection's secret. The run
        directory holds the token file and nothing else of paddock's.

        Args:
            connection: The Omnigent server's address and secret.
            workdir: The run's resolved working directory; unused, since
                every project shares one account.

        Returns:
            The run directory, mounted at the client's ``~/.omnigent``.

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
        account = OmnigentAccount(
            OmnigentApi(connection.host_url),
            state_dir,
            OMNIGENT_ADMIN_USERNAME,
            connection.secret,
        )
        login = account.login()
        run_directories = RunDirectories(state_dir, self._is_real_path_mounted)
        self._run_directories.append(run_directories)
        run_dir = run_directories.take().resolve()
        RunDirectories.write_token(
            run_dir, connection.container_url, login, time.time()
        )
        return {str(run_dir): VolumeSpec("/root/.omnigent", "rw")}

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
    DEFAULT_IMAGE = "ghcr.io/omnigent-ai/omnigent-server:v0.25.0"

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
