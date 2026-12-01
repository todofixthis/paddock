import fcntl
import itertools
import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import IO

from paddock.agents.omnigent.api import Login
from paddock.agents.state import HostState
from paddock.config.errors import PaddockEnvironmentError


class DockerMountCheck:
    """Says whether a running container mounts a host directory.

    It asks ``docker ps`` with a ``volume`` filter, which matches a bind
    mount's source only where the path is exactly the one the container
    was started with: a trailing slash or a different spelling of the
    same directory matches nothing. Give it the path paddock mounts.
    """

    def __call__(self, directory: Path) -> bool:
        """Report whether any running container mounts the directory.

        Args:
            directory: The host path, as it is passed to ``docker run``.

        Returns:
            ``True`` if a running container has it mounted.

        Raises:
            PaddockEnvironmentError: If ``docker ps`` fails, which must
                not be read as a free directory.
        """
        result = subprocess.run(
            ["docker", "ps", "-q", "--filter", f"volume={directory}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise PaddockEnvironmentError(
                f"[agent.server] paddock cannot tell whether a running "
                f"container uses {directory}: docker ps exited with status "
                f"{result.returncode}."
            )
        return bool(result.stdout.strip())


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
    """

    def __init__(
        self, state_dir: Path, is_mounted: Callable[[Path], bool] | None = None
    ) -> None:
        """Initialises the directories.

        Args:
            state_dir: The directory to keep ``runs`` in, which exists.
            is_mounted: Says whether a running container mounts a
                directory. Defaults to asking Docker.
        """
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
