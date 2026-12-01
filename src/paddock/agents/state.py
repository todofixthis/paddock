import contextlib
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path


class HostState:
    """The state paddock keeps on the host between runs (ADR 027)."""

    @staticmethod
    def home(environ: Mapping[str, str]) -> Path:
        """Return the directory paddock's state goes under, without making it.

        Args:
            environ: Environment variable mapping to read
                ``XDG_STATE_HOME`` from.
        """
        state_home = Path(environ.get("XDG_STATE_HOME", ""))
        if not state_home.is_absolute():
            state_home = Path.home() / ".local" / "state"
        return state_home

    @staticmethod
    def directory(name: str, environ: Mapping[str, str]) -> Path:
        """Return ``$XDG_STATE_HOME/paddock/<name>``, creating it.

        ``XDG_STATE_HOME`` falls back to ``~/.local/state`` when unset or
        empty, and when relative, which the XDG specification says to
        ignore. The directory holds credentials, so it and paddock's own
        directory above it are created with mode ``0700``, and given
        that mode where they already exist with another. The state home
        itself is other programs' too, and keeps its mode.

        Args:
            name: The directory's name: the agent whose state it holds.
            environ: Environment variable mapping to read
                ``XDG_STATE_HOME`` from.

        Returns:
            The directory, which exists.
        """
        state_home = HostState.home(environ)
        state_home.mkdir(parents=True, exist_ok=True)
        directory = state_home / "paddock" / name
        for private in (directory.parent, directory):
            private.mkdir(mode=0o700, exist_ok=True)
            # ``mkdir`` leaves an existing directory's mode as it finds it.
            private.chmod(0o700)
        return directory

    @staticmethod
    def write_private(path: Path, text: str) -> None:
        """Write a file holding a credential, replacing any already there.

        The text goes to a temporary file beside the target, created with
        mode ``0600`` and so never readable by another user, which then
        takes the target's place by rename. A reader therefore sees the
        old file or the whole new one, and the rename needs only the
        directory to be writable: it replaces a file this user could not
        write, such as one a container's root left behind.

        Args:
            path: The file to write, in a directory that exists.
            text: Its whole content.

        Raises:
            OSError: If the file cannot be written or moved into place.
                The temporary file is removed.
        """
        # ``mkstemp`` creates the file 0600 whatever the umask.
        descriptor, temporary = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}."
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary)
            raise
