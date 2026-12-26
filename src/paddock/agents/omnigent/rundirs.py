import fcntl
import itertools
import json
import re
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from paddock.agents.omnigent.api import Login
from paddock.agents.state import HostState
from paddock.config.errors import PaddockEnvironmentError


class DockerMountCheck:
    """Says whether a running container mounts a host directory.

    It compares the directory with the binds each running container was
    started with, which Docker keeps as they were passed. A mount's
    reported source is not asked for: Docker Desktop may spell it another
    way, and a filter on it would then match nothing. The comparison is
    of text, so a trailing slash or a different spelling of the same
    directory matches nothing. Give it the path paddock mounts.
    """

    # Prints one line for each container: its binds as a JSON list of
    # ``host:container[:mode]``, or ``null`` where it was given none.
    INSPECT_FORMAT = "{{json .HostConfig.Binds}}"

    # How often the containers are listed and inspected before a failed
    # inspect is an error. A container that stops between the two
    # commands fails the inspect, and is absent from the next listing.
    ATTEMPTS = 2

    def __call__(self, directory: Path) -> bool:
        """Report whether any running container mounts the directory.

        Args:
            directory: The host path, as it is passed to ``docker run``.

        Returns:
            ``True`` if a running container has it mounted.

        Raises:
            PaddockEnvironmentError: If ``docker ps`` fails, or ``docker
                inspect`` fails on every attempt, neither of which may
                be read as a free directory; or if there is no ``docker``
                to run.
        """
        for _ in range(self.ATTEMPTS):
            listing = self._docker("ps", "-q")
            if listing.returncode != 0:
                raise self._error(directory, "docker ps", listing.returncode)
            containers = listing.stdout.split()
            if not containers:
                return False
            inspection = self._docker(
                "inspect", "--format", self.INSPECT_FORMAT, *containers
            )
            # A failed inspect still prints the containers it found, which
            # says nothing of the ones it did not.
            if inspection.returncode == 0:
                return str(directory) in self._host_paths(inspection.stdout)
        raise self._error(directory, "docker inspect", inspection.returncode)

    @staticmethod
    def _docker(*arguments: str) -> subprocess.CompletedProcess[str]:
        """Run one ``docker`` command, capturing what it prints.

        Raises:
            PaddockEnvironmentError: If there is no ``docker`` to run. It
                is raised here so that the missing program is not taken
                for a missing file of paddock's own.
        """
        try:
            return subprocess.run(
                ["docker", *arguments], capture_output=True, text=True, check=False
            )
        except FileNotFoundError as error:
            raise PaddockEnvironmentError(
                "[docker] docker was not found on PATH."
            ) from error

    @staticmethod
    def _host_paths(inspected: str) -> set[str]:
        """Return the host part of every bind ``docker inspect`` printed.

        The host part is the text before the first colon: paddock runs
        on Linux and macOS, where no host path starts with a drive
        letter. A named volume's host part is its name, which is never
        an absolute path and so never equals a directory.
        """
        return {
            bind.partition(":")[0]
            for line in inspected.splitlines()
            if line.strip()
            for bind in json.loads(line) or []
        }

    @staticmethod
    def _error(directory: Path, command: str, status: int) -> PaddockEnvironmentError:
        """The error for a ``docker`` command that could not answer."""
        return PaddockEnvironmentError(
            f"[agent.server] paddock cannot tell whether a running container "
            f"uses {directory}: {command} exited with status {status}."
        )


@dataclass(frozen=True)
class HostIdentity:
    """The Omnigent host a run directory's client registers as (ADR 030).

    Args:
        host_id: The ID the server keys the host by: a UUID as 32
            lower-case hex characters.
        name: The name the server's web interface shows.
    """

    host_id: str
    name: str


class RunDirectories:
    """The reusable host directories Omnigent clients mount (ADR 027).

    Each run mounts its own ``<state_dir>/runs/<n>`` at the client's
    ``~/.omnigent``, since two running clients sharing one are coupled.
    A run takes the lowest ``n`` whose lock file it can lock and which no
    running container mounts; the second condition covers a paddock that
    was killed while its container ran on, leaving the lock free.

    The lock is held by this object, through an open file it keeps. It is
    released when the object is closed or dropped, and when the process
    exits, so the caller must keep the object alive for as long as the
    client runs.

    Beside ``runs`` is ``config``, the one directory every client mounts
    for Omnigent's setup (ADR 030).
    """

    # The ``host_id`` in the top-level ``host:`` block of Omnigent's
    # ``config.yaml``, quoted or not. It is as indented as the block's
    # first key: a deeper one belongs to a nested block, or is text. Every
    # line in between is indented, blank or a comment, so the block has
    # not ended.
    _CONFIG_HOST_ID = re.compile(
        r"""^host:[ \t]*(?:\#.*)?\n
            (?:[ \t]*(?:\#.*)?\n)*
            (?=(?P<indent>[ \t]+)[^\s\#])
            (?:(?:[ \t\#].*)?\n)*?
            (?P=indent)host_id:[ \t]*["']?(?P<host_id>[^\s"'\#]+)""",
        re.MULTILINE | re.VERBOSE,
    )

    def __init__(
        self, state_dir: Path, is_mounted: Callable[[Path], bool] | None = None
    ) -> None:
        """Initialises the directories.

        Args:
            state_dir: The directory to keep ``runs`` and ``config`` in,
                which exists.
            is_mounted: Says whether a running container mounts a
                directory. Defaults to asking Docker.
        """
        self._config = state_dir / "config"
        self._runs = state_dir / "runs"
        self._is_mounted = is_mounted or DockerMountCheck()
        # The open lock file of each directory taken, which holds its lock.
        self._locks: list[IO[str]] = []

    def take(self) -> Path:
        """Take the lowest-numbered directory no other run is using.

        Returns:
            The directory, which exists and stays this object's until the
            object is closed or dropped.

        Raises:
            PaddockEnvironmentError: If the mounted-check cannot tell.
                No directory is left locked.
        """
        self._runs.mkdir(mode=0o700, exist_ok=True)
        for number in itertools.count(1):
            directory = self._runs / str(number)
            lock = self._lock(directory)
            if lock is None:
                continue
            try:
                mounted = self._is_mounted(directory)
            except BaseException:
                lock.close()
                raise
            if mounted:
                lock.close()
                continue
            self._locks.append(lock)
            directory.mkdir(mode=0o700, exist_ok=True)
            return directory
        raise AssertionError("unreachable: the count never ends")

    def close(self) -> None:
        """Release every directory this object took."""
        for lock in self._locks:
            lock.close()
        self._locks.clear()

    def shared_config(self) -> Path:
        """Return the directory that holds every client's setup, creating it.

        It is never locked: every client mounts it at once.
        """
        self._config.mkdir(mode=0o700, exist_ok=True)
        return self._config

    @staticmethod
    def identity(run_dir: Path) -> HostIdentity:
        """Return the host a run directory's client is, creating it once.

        The identity is kept in ``<n>.host.json`` beside the directory,
        like the lock file, so that a client cannot change it. A
        directory whose client has registered under an ID of its own, in
        its ``config.yaml``, keeps that ID, since the server cannot
        delete a host.

        Args:
            run_dir: The directory as :meth:`take` returned it. The path
                a symbolic link resolves to would give another file and
                another name.

        Returns:
            The identity, whose name always follows the directory's. The
            file is rewritten where it does not hold exactly that.

        Raises:
            PaddockEnvironmentError: If the identity file exists and
                cannot be read. It is left as it is.
        """
        path = run_dir.with_name(f"{run_dir.name}.host.json")
        stored = RunDirectories._stored_identity(path)
        host_id = (
            RunDirectories._bare_host_id(stored.get("host_id"))
            or RunDirectories._config_host_id(run_dir / "config.yaml")
            or uuid.uuid4().hex
        )
        identity = HostIdentity(host_id=host_id, name=f"paddock-{run_dir.name}")
        content = {"host_id": identity.host_id, "name": identity.name}
        if stored != content:
            HostState.write_private(path, json.dumps(content))
        return identity

    @staticmethod
    def write_token(run_dir: Path, url: str, login: Login, now: float) -> None:
        """Write Omnigent's token file for one server into a run directory.

        The file is replaced whole, by rename: it holds only this entry,
        and a client's own rewrite of it under a container's root does
        not stop the next run writing a new one.

        Args:
            run_dir: The directory mounted at the client's ``~/.omnigent``.
            url: The server's URL as the client is given it. The client
                looks its token up under this URL less any trailing
                slash.
            login: The login whose tokens the client is to use.
            now: The Unix time of the login, from which the token's
                expiry is counted.
        """
        entry: dict[str, str | int] = {
            "expires_at": int(now) + login.expires_in,
            "token": login.token,
            "user_id": login.user_id,
        }
        if login.refresh_token is not None:
            entry["refresh_token"] = login.refresh_token
        HostState.write_private(
            run_dir / "auth_tokens.json", json.dumps({url.rstrip("/"): entry})
        )

    @staticmethod
    def _stored_identity(path: Path) -> dict[str, object]:
        """Return an identity file's content; empty if missing or damaged.

        Raises:
            PaddockEnvironmentError: If it cannot be read for any other
                reason. A new ID in its place would add a host to the
                server, which cannot delete one, so that is left to the
                user.
        """
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        # ``ValueError`` covers both invalid JSON and invalid UTF-8.
        except (FileNotFoundError, ValueError):
            return {}
        except OSError as error:
            raise PaddockEnvironmentError(
                f"[agent.server] paddock cannot read {path}: "
                f"{error.strerror or error}. It holds the ID of this run "
                f"directory's Omnigent host. Restore read access to it. "
                f"Deleting it registers a new host, and the server cannot "
                f"delete the old one."
            ) from error
        return stored if isinstance(stored, dict) else {}

    @staticmethod
    def _config_host_id(config: Path) -> str | None:
        """Return the host ID in a client's own ``config.yaml``, if any.

        A regular expression reads it because paddock has no YAML parser,
        and one field of a file Omnigent writes in one layout is no reason
        to add one. A file it cannot find an ID in, or that cannot be read
        at all, such as one a container's root owns, costs an extra host
        on the server, never the run.
        """
        try:
            text = config.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        match = RunDirectories._CONFIG_HOST_ID.search(text)
        return RunDirectories._bare_host_id(match["host_id"]) if match else None

    @staticmethod
    def _bare_host_id(value: object) -> str | None:
        """Return a host ID as 32 lower-case hex characters, or ``None``.

        Omnigent also accepts the dashed form and an old ``host_`` prefix,
        so an ID it wrote or was given may be in either.
        """
        if not isinstance(value, str):
            return None
        bare = value.replace("-", "").removeprefix("host_").lower()
        return bare if re.fullmatch(r"[0-9a-f]{32}", bare) else None

    @staticmethod
    def _lock(directory: Path) -> IO[str] | None:
        """Lock a directory's lock file, or return ``None`` if it is held.

        The lock file sits beside the directory, not in it, so that it is
        not part of what a client mounts.
        """
        lock = directory.with_name(f"{directory.name}.lock").open("w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            return None
        except BaseException:
            lock.close()
            raise
        return lock
