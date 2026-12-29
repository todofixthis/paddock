import logging
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

from class_registry.base import BaseRegistry

from paddock.agents import BaseAgent, FinishedRun, agent_registry
from paddock.agents.errors import AgentError
from paddock.agents.pairing import AgentPairing
from paddock.agents.servers import BaseServer, ServerConnection, server_registry
from paddock.cli import parse_args
from paddock.config.errors import ConfigError, PaddockEnvironmentError
from paddock.config.filters import VolumeSpec
from paddock.config.loader import ConfigLoader, ResolvedConfig
from paddock.config.model import BuildConfig, Config
from paddock.config.project_dir import ProjectDirManager
from paddock.docker.builder import DockerCommandBuilder
from paddock.docker.factory import ImageSourceFactory
from paddock.docker.server import ServerLauncher
from paddock.docker.version import DockerVersion
from paddock.run_output import RunOutput

logger = logging.getLogger("paddock")


def _setup_logging(quiet: bool) -> None:
    if quiet:
        logging.disable(logging.CRITICAL)
    else:
        logging.basicConfig(level=logging.INFO, format="%(message)s")


def _log_network_peers(network: str) -> None:
    """Log names of other containers running on the same network."""
    result = subprocess.run(
        ["docker", "ps", "--filter", f"network={network}", "--format={{.Names}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0 and result.stdout.strip():
        for name in result.stdout.strip().splitlines():
            logger.info("  - %s", name)


def _resolve_workdir(raw: str | None) -> Path:
    """Resolve the working directory to an absolute real path, or exit 1.

    Resolved once here so the mount, the container name, the ``.paddock``
    lifecycle and the ``[projects]`` lookup all see the same path.

    Args:
        raw: The ``--workdir`` value, or ``None`` for the current directory.

    Returns:
        The resolved working directory.
    """
    workdir = Path(raw).resolve() if raw else Path.cwd().resolve()
    if not workdir.is_dir():
        print(
            f'[workdir] Path "{raw or workdir}" does not exist or is not a directory',
            file=sys.stderr,
        )
        sys.exit(1)
    return workdir


def _resolve_pairing(
    agent_key: str,
    server_key: str | None,
    *,
    agents: BaseRegistry[BaseAgent] = agent_registry,
    servers: BaseRegistry[BaseServer] = server_registry,
) -> AgentPairing:
    """Resolve the chosen client and server, or exit 1 saying why not.

    Resolved before the ``.paddock`` directory is created, so a typo in an
    agent key never leaves the filesystem to unwind.

    Args:
        agent_key: The chosen client's registry key, from the resolved config.
        server_key: The chosen server's registry key, or ``None`` for none.
        agents: The registry of clients.
        servers: The registry of servers.

    Returns:
        The pairing, with both halves instantiated.
    """
    try:
        return AgentPairing.resolve(
            agent_key, server_key, agents=agents, servers=servers
        )
    except AgentError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)


def _start_server(
    pairing: AgentPairing,
    resolved: ResolvedConfig,
    workdir: Path,
    *,
    dry_run: bool,
    quiet: bool,
) -> ServerConnection | None:
    """Make the chosen server available before the client starts (ADR 019).

    Every check runs before the server is started, and the server before
    ``.paddock`` is created.

    Args:
        pairing: The chosen client and server.
        resolved: The resolved config.
        workdir: The run's workdir.
        dry_run: Check everything, but start nothing.
        quiet: Suppress the server's ``docker run`` line.

    Returns:
        The connection for a paired client; ``None`` with no server, or for a
        client chosen beside a server it does not speak to.

    Raises:
        PaddockEnvironmentError: If the server cannot be used.
    """
    server = pairing.server
    if server is None:
        return None
    key = server.SERVER_KEY
    if pairing.is_paired:
        DockerCommandBuilder.check_paired_network(
            resolved.config.network,
            agent_key=resolved.agent_key,
            server_key=key,
        )
    DockerVersion.require_minimum()

    # The loader resolves settings for every installed server it is given, and
    # the pairing came from the same registry.
    assert resolved.server_settings is not None
    launcher = ServerLauncher(server, resolved.server_settings, environ=os.environ)
    needs_workdir = pairing.is_paired and server.REQUIRES_WORKDIR_MOUNT
    result = launcher.launch(
        workdir=workdir if needs_workdir else None, dry_run=dry_run
    )

    if result.run_argv is not None and not quiet:
        print(shlex.join(result.run_argv))
    if result.drifted:
        logger.warning(
            'Server "%s" is running with settings that differ from your '
            "config; they apply when it is recreated: docker rm -f "
            "paddock-server-%s",
            key,
            key,
        )
    if not pairing.is_paired:
        logger.info(
            'Server: %s (not connected: agent "%s" speaks no server protocol)',
            key,
            resolved.agent_key,
        )
        return None
    logger.info("Server: %s (%s)", key, result.connection.host_url)
    return result.connection


def _prepare_run(
    agent: BaseAgent,
    connection: ServerConnection | None,
    workdir: Path,
    *,
    dry_run: bool,
) -> Mapping[str, VolumeSpec]:
    """Let a paired client prepare the host for this run (ADR 027).

    A dry run prepares nothing, since the client may call its server and
    write to the host, and so cannot show the mounts and the environment a
    real run would add.

    Args:
        agent: The chosen client.
        connection: The paired server's connection; ``None`` for a client
            that is not paired, which is never prepared.
        workdir: The run's workdir.
        dry_run: Skip the preparation, and say so if the client has one.

    Returns:
        The extra mounts the client named; none when it was not prepared.

    Raises:
        PaddockEnvironmentError: If the client cannot prepare the run.
    """
    if connection is None:
        return {}
    if not dry_run:
        return agent.prepare_run(connection, workdir)
    # A client that inherits the hook prepares nothing, so nothing is missing.
    if type(agent).prepare_run is not BaseAgent.prepare_run:
        logger.info(
            "Dry run: skipped the client's run preparation; its mounts and per-run "
            "environment are not shown"
        )
    return {}


def _prepare_image(config: Config, build: BuildConfig, agent: BaseAgent) -> None:
    """Build or pull the image as ``build.policy`` requires, or exit.

    A failed build or pull exits with Docker's status, Docker having already
    printed why.

    Args:
        config: The merged config, for the image to refresh.
        build: The merged config's ``build`` table.
        agent: The resolved agent, whose build args a build passes.
    """
    source = ImageSourceFactory.from_config(
        build, agent_build_args=agent.get_build_args(), environ=os.environ
    )
    try:
        refreshed = source.refresh(config.image)
    except subprocess.CalledProcessError as e:
        sys.exit(e.returncode)
    outcome = "triggered" if refreshed else "skipped (up to date)"
    logger.info("Image %s: %s", source.action, outcome)


def _resume_args(agent: BaseAgent, finished: FinishedRun) -> list[str] | None:
    """Ask the client for the arguments that resume its run's session.

    Clients come from entry points, so a third party's hook may raise; that
    costs the hint, never the client's exit code (ADR 029).

    Args:
        agent: The client that ran.
        finished: What the client may need to know of its run.

    Returns:
        The client's resume arguments; ``None`` or an empty list for no hint.
    """
    try:
        return agent.get_resume_args(finished)
    # Blind on purpose: any exception from a third party's hook costs only the
    # hint. ruff reads its suppression only from the line it reports.
    except Exception as e:  # noqa: BLE001
        logger.warning(
            'Agent "%s" could not name the session to resume: %r', agent.AGENT_KEY, e
        )
        return None


def run(
    argv: list[str] | None = None,
    *,
    agents: BaseRegistry[BaseAgent] = agent_registry,
    servers: BaseRegistry[BaseServer] = server_registry,
) -> None:
    """Run paddock.

    Args:
        argv: The command line, or ``None`` for the process's own.
        agents: The registry of clients.
        servers: The registry of servers.
    """
    parsed = parse_args(argv if argv is not None else sys.argv[1:])
    _setup_logging(parsed.quiet)

    workdir = _resolve_workdir(parsed.workdir)

    loader = ConfigLoader(agents=agents, servers=servers)
    try:
        resolved = loader.resolve(parsed, workdir, environ=dict(os.environ))
    except* ConfigError as eg:
        for err in eg.exceptions:
            print(str(err), file=sys.stderr)
        sys.exit(1)

    config = resolved.config
    pairing = _resolve_pairing(
        resolved.agent_key, resolved.server_key, agents=agents, servers=servers
    )
    agent = pairing.client
    resume_args: list[str] | None = None

    try:
        connection = _start_server(
            pairing, resolved, workdir, dry_run=parsed.dry_run, quiet=parsed.quiet
        )
        # Before the client prepares the run: the preparation may change
        # its server, which a run that then has no image must not do.
        if not parsed.dry_run and config.build is not None:
            _prepare_image(config, config.build, agent)
        run_volumes = _prepare_run(agent, connection, workdir, dry_run=parsed.dry_run)
        with ProjectDirManager(
            workdir,
            readonly=resolved.project_dir_readonly,
            enabled=resolved.project_toml_enabled,
        ) as project_dir_volume:
            command_builder = DockerCommandBuilder(
                config=config,
                agent=agent,
                workdir=workdir,
                project_dir_volume=project_dir_volume,
                connection=connection,
                run_volumes=run_volumes,
            )
            logger.info("Using image: %s", config.image)
            logger.info("Agent: %s", resolved.agent_key)
            for host_or_name, container_spec in command_builder.volumes:
                logger.info("Mounting %s -> %s", host_or_name, container_spec)
            if config.network:
                logger.info("Network: %s", config.network)
                logger.info("Other containers on this network:")
                _log_network_peers(config.network)

            agent_args = [*resolved.extra_args, *parsed.agent_args]
            # Built once, so the client's run hook runs once and the printed
            # command is the one executed.
            docker_argv = command_builder.build(
                command=parsed.command, agent_args=agent_args
            )

            if not parsed.quiet:
                print(shlex.join(docker_argv))

            if parsed.dry_run:
                sys.exit(0)

            # The printed commands go to stdout and the markers to stderr;
            # flushed so a piped stdout still shows the commands first.
            sys.stdout.flush()
            RunOutput.started(resolved.agent_key)
            started_at = time.time()
            result = subprocess.run(
                docker_argv,
                env={**os.environ, **command_builder.environment.secrets},
                check=False,
            )
            exit_code = result.returncode
            RunOutput.exited(resolved.agent_key, exit_code)
            # A replacement command ran no client session to resume (ADR 007),
            # and --quiet would hide the hint, so the lookup, which may call
            # the server, is skipped.
            if not parsed.command and not parsed.quiet:
                resume_args = _resume_args(
                    agent,
                    FinishedRun(
                        agent_args=tuple(agent_args),
                        connection=connection,
                        started_at=started_at,
                        workdir=workdir,
                    ),
                )
        # After the block, so any warning about leaving ``.paddock`` in place
        # comes first and the hint is the last thing paddock prints.
        # An empty list names no session, as ``None`` does.
        if resume_args:
            RunOutput.resume_hint(parsed.paddock_args, resume_args)
        sys.exit(exit_code)
    except PaddockEnvironmentError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)


def main() -> None:
    run()


if __name__ == "__main__":
    main()
