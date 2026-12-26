import re
import uuid
from collections.abc import Sequence
from pathlib import Path

from paddock.agents import BaseAgent, FinishedRun
from paddock.config.filters import VolumeSpec

# Claude Code's long flags that choose which session a run uses, from its CLI
# reference (``claude --help``). A user argument naming one means paddock must
# add no ``--session-id`` of its own.
_SESSION_FLAGS = frozenset(
    {
        "--continue",
        "--from-pr",
        "--resume",
        "--session-id",
        "--teleport",
    }
)

# ``-c`` and ``-r`` choose a session too, and Claude Code also reads them out of
# a joined argument such as ``-cp`` or ``-r<ID>``. This also matches a value
# joined to another flag, as in ``-nrefactor``: that costs the run only its
# hint, where missing one fails the run, since Claude Code rejects
# ``--session-id`` beside either flag.
_SHORT_SESSION_FLAG_PATTERN = re.compile(r"-[A-Za-z]*[cr]")

# Flags no generated ID can go beside: Claude Code exits when ``--environment``
# (or ``--pool``, its older name) meets ``--session-id``, ``--bg`` ignores the
# ID and chooses its own, and ``--cloud`` runs the session in the cloud, not in
# paddock's container.
_NO_GENERATED_ID_FLAGS = frozenset(
    {"--background", "--bg", "--cloud", "--environment", "--pool"}
)

# What a subcommand looks like. Claude Code recognises some, such as ``logs``
# and ``rm``, only as its very first argument, and sends them to the model as
# a prompt when ``--session-id`` comes first. Matching the shape rather than a
# list of names covers a subcommand that a later release adds; the price is
# that a one-word prompt such as ``hi`` gets no hint.
_SUBCOMMAND_PATTERN = re.compile(r"[a-z][a-z-]*")

# The session flags whose value can be a session ID. Their short form takes no
# ``=``: Claude Code reads the value of ``-r=<ID>`` as ``=<ID>``.
_ID_FLAGS = frozenset({"--resume", "--session-id", "-r"})
_ID_FLAG_PREFIXES = ("--resume=", "--session-id=")

# ``--resume`` also takes a session's name or a search term, and only a UUID
# is sure to be the name of the session's transcript.
_SESSION_ID_PATTERN = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class ClaudeAgent(BaseAgent):
    AGENT_KEY = "claude"

    # The ID paddock or the user gave this run's session, or None when the
    # run's arguments leave it unclear or get_run_args has not run.
    _session_id: str | None = None

    def get_command(self) -> list[str]:
        return ["claude"]

    def get_run_args(self, agent_args: Sequence[str]) -> list[str]:
        """Settle the run's session ID, so its hint can name it.

        An ID the user's arguments name is kept. Unless they choose a session
        some other way or rule out a generated ID, the run gets a fresh
        ``--session-id``.

        Args:
            agent_args: The configured ``extra_args`` and the user's own
                arguments.

        Returns:
            ``["--session-id", <uuid4>]``, or ``[]`` when an argument already
            chooses a session or no generated ID can go with them.
        """
        self._session_id = None
        if self._rules_out_generated_id(agent_args):
            return []
        if any(self._chooses_session(arg) for arg in agent_args):
            self._session_id = self._find_named_session(agent_args)
            return []
        self._session_id = str(uuid.uuid4())
        return ["--session-id", self._session_id]

    @staticmethod
    def _rules_out_generated_id(agent_args: Sequence[str]) -> bool:
        """Report whether a generated ID would break or mislead this run.

        Args:
            agent_args: The configured ``extra_args`` and the user's own
                arguments.
        """
        # Behind any other argument, ``rm`` and its like are already prompts,
        # so paddock's ID changes nothing there.
        if agent_args and _SUBCOMMAND_PATTERN.fullmatch(agent_args[0]):
            return True
        return any(
            arg.partition("=")[0] in _NO_GENERATED_ID_FLAGS for arg in agent_args
        )

    @staticmethod
    def _chooses_session(arg: str) -> bool:
        """Report whether paddock must treat an argument as a session flag.

        Args:
            arg: One of the agent's arguments.
        """
        return (
            arg.partition("=")[0] in _SESSION_FLAGS
            or _SHORT_SESSION_FLAG_PATTERN.match(arg) is not None
        )

    @classmethod
    def _find_named_session(cls, agent_args: Sequence[str]) -> str | None:
        """Find the session ID that the arguments name outright.

        Args:
            agent_args: Arguments holding at least one session flag.

        Returns:
            The ID in lower case, as Claude Code names its transcripts, or
            ``None`` when the arguments don't settle which session the run
            uses.
        """
        # Claude Code gives a forked session a new ID, which paddock can't
        # know.
        if "--fork-session" in agent_args:
            return None
        positions = [i for i, arg in enumerate(agent_args) if cls._chooses_session(arg)]
        if len(positions) != 1:
            return None
        position = positions[0]
        arg = agent_args[position]
        if arg in _ID_FLAGS:
            value = next(iter(agent_args[position + 1 :]), "")
        elif arg.startswith(_ID_FLAG_PREFIXES):
            value = arg.partition("=")[2]
        else:
            return None
        session_id = value.lower()
        return session_id if _SESSION_ID_PATTERN.fullmatch(session_id) else None

    def get_resume_args(self, run: FinishedRun) -> list[str] | None:
        """Name the session once Claude Code has saved its transcript.

        Claude Code saves no transcript for a new session quit before its
        first message, so there is nothing to resume. The transcript is found
        by its ID under every project directory, rather than by deriving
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
