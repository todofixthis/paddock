from collections.abc import Mapping
from pathlib import Path


class HostState:
    """The state paddock keeps on the host between runs (ADR 027)."""

    @staticmethod
    def directory(name: str, environ: Mapping[str, str]) -> Path:
        """Return ``$XDG_STATE_HOME/paddock/<name>``, creating it.

        ``XDG_STATE_HOME`` falls back to ``~/.local/state`` when unset or
        empty, and when relative, which the XDG specification says to
        ignore. The directory holds credentials, so it and paddock's own
        directory above it are created with mode ``0700``.

        Args:
            name: The directory's name: the agent whose state it holds.
            environ: Environment variable mapping to read
                ``XDG_STATE_HOME`` from.

        Returns:
            The directory, which exists.
        """
        state_home = Path(environ.get("XDG_STATE_HOME", ""))
        if not state_home.is_absolute():
            state_home = Path.home() / ".local" / "state"
        state_home.mkdir(parents=True, exist_ok=True)
        directory = state_home / "paddock" / name
        for private in (directory.parent, directory):
            private.mkdir(mode=0o700, exist_ok=True)
        return directory
