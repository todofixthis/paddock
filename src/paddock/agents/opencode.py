import base64
import re
import uuid
from collections.abc import Sequence

from paddock.agents import BaseAgent, FinishedRun
from paddock.agents.http import LoopbackClient
from paddock.agents.servers import BaseServer, Secret, ServerConnection
from paddock.config.errors import PaddockEnvironmentError
from paddock.config.filters import VolumeSpec

# The protocol name that pairs OpenCode's client with its server.
OPENCODE_PROTOCOL = "opencode"

# OpenCode reads its password from this variable on both sides, and takes
# this fixed username with it over HTTP Basic.
OPENCODE_PASSWORD_ENV = "OPENCODE_PASSWORD"
OPENCODE_USERNAME = "opencode"

# Stops a client or server replacing the version the image pins.
OPENCODE_FIXED_ENV = {"OPENCODE_DISABLE_AUTOUPDATE": "1"}

# The arguments OpenCode's interface takes that leave the choice of session
# to paddock. With _SESSION_FLAGS, this is an allowlist, not a list of
# arguments to skip, because OpenCode rejects ``-s`` ahead of a subcommand: a
# subcommand missing from a skip list would fail the run, where one missing
# here only loses the hint.
_INTERFACE_SWITCHES = frozenset({"--auto"})
_INTERFACE_VALUE_FLAGS = frozenset({"--prompt", "-p"})

# OpenCode's flags that name the session to open. ``-c`` and ``--continue``
# are not among them: they open the last session, whose ID paddock can't tell.
_SESSION_FLAGS = frozenset({"--session", "-s"})

# A user's session ID goes into a request path, where one holding ``/`` or
# ``?`` could reach another of the server's routes.
_SESSION_ID_PATTERN = re.compile(r"ses[0-9A-Za-z_]*")


class OpenCodeAgent(BaseAgent):
    """OpenCode's terminal client, which runs none of the agent's tools.

    It is sandboxed all the same: it loads plugins from the project it
    starts in (ADR 018).
    """

    AGENT_KEY = "opencode"
    DEFAULT_SERVER = "opencode"
    PROTOCOL = OPENCODE_PROTOCOL

    # The ID paddock or the user gave this run's session, or None when the
    # run's arguments leave it unclear or get_run_args has not run.
    _session_id: str | None = None

    def get_command(self) -> list[str]:
        return ["opencode"]

    def get_volumes(self) -> dict[str, VolumeSpec]:
        """Mount nothing: sign-in and sessions live in the server."""
        return {}

    def get_scratch_volumes(self, image: str) -> dict[str, VolumeSpec]:
        """Keep the interface's own state between runs (ADR 021).

        One volume whatever the image, since the state is the interface's
        and not the image's.
        """
        return {
            "paddock-client-opencode-state": VolumeSpec(
                "/root/.local/state/opencode", "rw"
            )
        }

    def get_build_args(self) -> dict[str, str]:
        return {"AGENT": "opencode"}

    def get_server_args(self, connection: ServerConnection) -> list[str]:
        """Name the server by flag: OpenCode reads no variable for it."""
        return ["--server", connection.container_url]

    def get_server_env(self, connection: ServerConnection) -> dict[str, str | Secret]:
        return {**OPENCODE_FIXED_ENV, OPENCODE_PASSWORD_ENV: connection.secret}

    def get_run_args(self, agent_args: Sequence[str]) -> list[str]:
        """Settle the run's session ID, so its hint can name it.

        An ID the user's arguments name is kept. When every argument leaves
        the choice to paddock, the run gets a fresh one, and OpenCode creates
        the session under it at the first message.

        Args:
            agent_args: The configured ``extra_args`` and the user's own
                arguments.

        Returns:
            ``["-s", "ses_<32 hex digits>"]``, or ``[]`` when an argument
            names a session or is not a known interface flag.
        """
        self._session_id = None
        named_ids = self._find_named_sessions(agent_args)
        if named_ids is None:
            return []
        if named_ids:
            # OpenCode's choice between two session flags is unverified.
            if len(named_ids) == 1 and _SESSION_ID_PATTERN.fullmatch(named_ids[0]):
                self._session_id = named_ids[0]
            return []
        self._session_id = f"ses_{uuid.uuid4().hex}"
        return ["-s", self._session_id]

    @staticmethod
    def _find_named_sessions(agent_args: Sequence[str]) -> list[str] | None:
        """List the value of each session flag in these arguments.

        Args:
            agent_args: The configured ``extra_args`` and the user's own
                arguments.

        Returns:
            The values, unchecked; an empty list means paddock can safely
            add ``-s``. ``None`` when any argument is neither a known
            interface flag, a session flag, nor such a flag's value.
        """
        named_ids: list[str] = []
        remaining = iter(agent_args)
        for arg in remaining:
            if arg in _INTERFACE_SWITCHES or arg.startswith("--prompt="):
                continue
            if arg.startswith("--session="):
                named_ids.append(arg.removeprefix("--session="))
                continue
            if arg not in _INTERFACE_VALUE_FLAGS | _SESSION_FLAGS:
                return None
            # How OpenCode reads a value starting with ``-`` is unverified,
            # so one counts as missing, the same as no value at all.
            value = next(remaining, "-")
            if value.startswith("-"):
                return None
            if arg in _SESSION_FLAGS:
                named_ids.append(value)
        return named_ids

    def get_resume_args(self, run: FinishedRun) -> list[str] | None:
        """Name the session once OpenCode's server has it.

        A new session quit before its first message was never created, so
        there is nothing to resume.

        Args:
            run: The finished run.

        Returns:
            ``["-s", <session ID>]``, or ``None`` with no stored ID, no
            paired server, or no answer from it that names the session.
        """
        if self._session_id is None or run.connection is None:
            return None
        client = LoopbackClient(OpenCodeServer.READY_TIMEOUT)
        try:
            status, body = client.request(
                "GET",
                f"{run.connection.host_url}/api/session/{self._session_id}",
                headers=OpenCodeServer.auth_headers(run.connection.secret),
            )
        except PaddockEnvironmentError:
            return None
        # The status alone proves nothing: OpenCode answers a path it does
        # not route with 200 and its web interface's page.
        session = body.get("data") if isinstance(body, dict) else None
        found_id = session.get("id") if isinstance(session, dict) else None
        if status != 200 or found_id != self._session_id:
            return None
        return ["-s", self._session_id]


class OpenCodeServer(BaseServer):
    """OpenCode's server, which runs every tool the agent uses (ADR 021)."""

    SERVER_KEY = "opencode"
    PROTOCOL = OPENCODE_PROTOCOL
    CONTAINER_PORT = 4096
    REQUIRES_WORKDIR_MOUNT = True

    # Seconds one request to the server may take: a readiness probe that
    # takes longer counts as not ready, and a client's session lookup as
    # finding no session.
    READY_TIMEOUT = 2.0

    def get_command(self) -> list[str]:
        """Listen on every interface, so clients on the network reach it."""
        port = str(self.CONTAINER_PORT)
        return ["opencode", "serve", "--hostname", "0.0.0.0", "--port", port]

    def get_scratch_volumes(self) -> dict[str, VolumeSpec]:
        """Keep the database and state out of the container (ADR 021).

        Not the host's OpenCode directories by default: a host
        ``opencode`` would open the same database beside this server. A
        user shares one by mounting it at the same path.
        """
        return {
            "paddock-server-opencode-data": VolumeSpec(
                "/root/.local/share/opencode", "rw"
            ),
            "paddock-server-opencode-state": VolumeSpec(
                "/root/.local/state/opencode", "rw"
            ),
        }

    def get_build_args(self) -> dict[str, str]:
        return {"AGENT": "opencode"}

    def get_env(self, secret: str) -> dict[str, str | Secret]:
        """Always set a password: without one OpenCode mints its own."""
        return {**OPENCODE_FIXED_ENV, OPENCODE_PASSWORD_ENV: secret}

    @staticmethod
    def auth_headers(secret: str) -> dict[str, str]:
        """Build the HTTP Basic header OpenCode's API requires.

        Args:
            secret: The server's password.
        """
        credentials = f"{OPENCODE_USERNAME}:{secret}".encode()
        token = base64.b64encode(credentials).decode()
        return {"Authorization": f"Basic {token}"}

    def is_ready(self, connection: ServerConnection) -> bool:
        """Report whether ``GET /api/info`` answers 200 with the password.

        OpenCode answers 503 while starting and 401 without the password.
        """
        client = LoopbackClient(self.READY_TIMEOUT)
        try:
            status, _ = client.request(
                "GET",
                f"{connection.host_url}/api/info",
                headers=self.auth_headers(connection.secret),
            )
        except PaddockEnvironmentError:
            # A server still starting refuses connections.
            return False
        return status == 200
