import uuid
from collections.abc import Sequence
from pathlib import Path

from paddock.agents import BaseAgent, FinishedRun
from paddock.config.filters import VolumeSpec

# Claude Code's flags that choose which session a run uses, from its CLI
# reference (``claude --help``). A user argument naming one means paddock must
# add no ``--session-id`` of its own.
_SESSION_FLAGS = frozenset(
    {
        "--continue",
        "--from-pr",
        "--resume",
        "--session-id",
        "--teleport",
        "-c",
        "-r",
    }
)


class ClaudeAgent(BaseAgent):
    AGENT_KEY = "claude"

    # The ID given to this run, or None when the user chose a session or
    # get_run_args has not run.
    _session_id: str | None = None

    def get_command(self) -> list[str]:
        return ["claude"]

    def get_run_args(self, agent_args: Sequence[str]) -> list[str]:
        """Give the run a fresh ``--session-id``, so its hint can name it.

        Args:
            agent_args: The configured ``extra_args`` and the user's own
                arguments.

        Returns:
            ``["--session-id", <uuid4>]``, or ``[]`` when an argument already
            chooses a session; the ID is then not stored, so no hint follows.
        """
        self._session_id = None
        for arg in agent_args:
            if arg.partition("=")[0] in _SESSION_FLAGS:
                return []
        self._session_id = str(uuid.uuid4())
        return ["--session-id", self._session_id]

    def get_resume_args(self, run: FinishedRun) -> list[str] | None:
        """Name the session once Claude Code has saved its transcript.

        Claude Code saves no transcript for a run quit before its first
        message, so there is nothing to resume. The transcript is found by
        its ID under every project directory, rather than by deriving
        Claude Code's name for the workdir.

        Args:
            run: The finished run.

        Returns:
            ``["--resume", <session ID>]``, or ``None`` with no stored ID or
            no transcript.
        """
        if self._session_id is None:
            return None
        projects = Path.home() / ".claude" / "projects"
        if not any(projects.glob(f"*/{self._session_id}.jsonl")):
            return None
        return ["--resume", self._session_id]

    def get_volumes(self) -> dict[str, VolumeSpec]:
        """Mount Claude Code's config directory and global config file.

        Claude Code keeps onboarding and account state in ``~/.claude.json``,
        beside ``~/.claude`` rather than inside it; without it every run
        starts with onboarding.

        Note:
            ``~/.claude.json`` is mounted only when it is a file. A missing
            path would reach ``docker run -v``, which creates it as a
            directory and breaks the host's Claude Code; a directory is no
            config file to mount. Without it, runs still start at
            onboarding.

            Claude Code saves this file by temp file + rename, which fails
            with ``EBUSY`` on a single-file bind mount; Claude Code falls
            back to writing in place. If a release drops that fallback,
            this mount stops persisting anything.

            The mount pins the file's inode, and the host's Claude Code
            renames a new file into place on each save. A container
            running at the time keeps the old inode: it reads stale state
            and its later writes are lost.
        """
        home = Path.home()
        volumes = {str(home / ".claude"): VolumeSpec("/root/.claude", "rw")}
        claude_json = home / ".claude.json"
        if claude_json.is_file():
            volumes[str(claude_json)] = VolumeSpec("/root/.claude.json", "rw")
        return volumes

    def get_build_args(self) -> dict[str, str]:
        return {"AGENT": "claude"}
