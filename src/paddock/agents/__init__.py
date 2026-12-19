from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from class_registry.entry_points import EntryPointClassRegistry

from paddock.agents.servers import Secret, ServerConnection
from paddock.config.filters import VolumeSpec

agent_registry: EntryPointClassRegistry["BaseAgent"] = EntryPointClassRegistry(
    "paddock.agents"
)


@dataclass(frozen=True)
class FinishedRun:
    """What a client's :meth:`BaseAgent.get_resume_args` knows of its run."""

    agent_args: tuple[str, ...]
    """The configured ``extra_args``, then the user's arguments after ``--``."""

    connection: ServerConnection | None
    """The paired server's connection; ``None`` for a client not paired."""

    started_at: float
    """Unix time taken just before the client's container started."""

    workdir: Path
    """The run's resolved working directory."""


class BaseAgent(ABC):
    """The client half of an agent: what runs in the per-run container (ADR 018)."""

    AGENT_KEY: ClassVar[str]

    # The server ``agent = "<key>"`` brings with it; ``None`` for no server.
    DEFAULT_SERVER: ClassVar[str | None] = None

    # The server protocol this client speaks; ``None`` for a client that
    # needs no server. A client is paired with a server naming the same one.
    PROTOCOL: ClassVar[str | None] = None

    @abstractmethod
    def get_command(self) -> list[str]:
        """
        Default command to run in the container.

        Example: ['claude'] for ClaudeAgent, ['/bin/bash'] for ShellAgent.
        """

    @abstractmethod
    def get_volumes(self) -> dict[str, VolumeSpec]:
        """
        Host-path-keyed volume mounts specific to this agent.

        Values are :class:`~paddock.config.filters.VolumeSpec` instances.
        Example: {'/home/user/.claude': VolumeSpec('/root/.claude', 'rw')}
        """

    def get_scratch_volumes(self, image: str) -> dict[str, VolumeSpec]:
        """
        Named Docker volumes (not host paths) to create and mount.

        Keys are volume names, values are :class:`~paddock.config.filters.VolumeSpec`
        instances. Override when the agent needs persistent storage that must not
        be shared with the host.
        Example: {'paddock_ubuntu_22_04_claude': VolumeSpec('/scratch', 'rw')}
        """
        return {}

    def get_build_args(self) -> dict[str, str]:
        """
        Docker build args to pass when building the paddock base image.

        Used when the built-in Dockerfile is referenced in the build config.
        Example: {'AGENT': 'claude'}
        """
        return {}

    def get_server_args(self, connection: ServerConnection) -> list[str]:
        """
        Arguments that point this client at its paired server.

        Placed after the command and before any configured ``extra_args``.
        They are part of the command paddock prints, so never put
        ``connection.secret`` here: pass it through :meth:`get_server_env`.

        Args:
            connection: The paired server's address and secret.
        """
        return []

    def get_server_env(
        self, connection: ServerConnection
    ) -> Mapping[str, str | Secret]:
        """
        Environment variables that connect this client to its paired server.

        Paddock prints each value in the client's ``docker run`` command,
        except one that contains ``connection.secret`` or is wrapped in
        :class:`~paddock.agents.servers.Secret`. Wrap any value derived from
        the secret that no longer contains it.

        Args:
            connection: The paired server's address and secret.
        """
        return {}

    def prepare_run(
        self, connection: ServerConnection, workdir: Path
    ) -> Mapping[str, VolumeSpec]:
        """
        Prepare the host for one run of this client and name extra mounts.

        Called once for a paired client, after its server is ready and before
        its container starts. Not called on a dry run, so it may call the
        server and write to the host. Raise ``PaddockEnvironmentError`` to
        stop the run.

        Args:
            connection: The paired server's address and secret.
            workdir: The run's resolved working directory.

        Returns:
            Mounts the client's container gets after all its others, keyed
            by host path or volume name.
        """
        return {}

    def get_run_args(self, agent_args: Sequence[str]) -> list[str]:
        """
        Arguments this client adds to its own command for one run (ADR 028).

        Called once per run that has no replacement command, dry runs
        included, as the client's command is built. Placed after any
        :meth:`get_server_args` and before the configured ``extra_args``.
        They are part of the command paddock prints.

        Args:
            agent_args: The configured ``extra_args``, then the user's
                arguments after ``--``, so the client can leave out an
                argument the user already chose.

        Returns:
            The arguments to add; none by default.
        """
        return []

    def get_resume_args(self, run: FinishedRun) -> list[str] | None:
        """
        Arguments that resume the session this client's run used (ADR 028).

        Called once after a real run's client exits; never on a dry run, or
        after a run whose command was replaced. Paddock prints them after
        ``paddock``, the user's own arguments and ``--``, as the last thing
        it prints. Return ``None`` rather than raise when no session can be
        named: paddock logs an exception as a warning and prints no hint.
        Paddock waits for this hook before it exits, so give any network
        lookup a timeout.

        Args:
            run: The finished run's arguments, connection, start time and
                workdir.

        Returns:
            The resume arguments; ``None`` or an empty list for no hint.
        """
        return None
