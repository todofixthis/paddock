import logging
import shlex
from collections.abc import Sequence

logger = logging.getLogger("paddock")


class RunOutput:
    """What paddock logs around a client's run, so ``run()`` only calls it.

    Every line goes to stderr through the ``paddock`` logger at INFO, so
    ``--quiet`` silences it with the rest of paddock's log. The markers'
    prefixes are fixed so an end-to-end test can find the agent's output
    between them.
    """

    @staticmethod
    def started(agent_key: str) -> None:
        """Mark where the client's output starts.

        Args:
            agent_key: The client's registry key.
        """
        logger.info("▶️ paddock: %s started", agent_key)

    @staticmethod
    def exited(agent_key: str, code: int) -> None:
        """Mark where the client's output ends, and how it exited.

        Args:
            agent_key: The client's registry key.
            code: The client's exit code, which is also paddock's.
        """
        logger.info("⏹️ paddock: %s exited with code %d", agent_key, code)

    @staticmethod
    def resume_hint(paddock_args: Sequence[str], resume_args: Sequence[str]) -> None:
        """Log the paddock command that resumes the client's session (ADR 029).

        The user's arguments after ``--`` are left out, since they may hold a
        one-off prompt.

        The label names the agent's own command because a client may print
        its own hint above paddock's exit marker: Claude Code prints
        ``claude --resume <id>``, which resumes on the host, outside the
        container. Paddock found no way to suppress that line or to make it
        print paddock's command; ADR 029's Option 5 says why.

        Args:
            paddock_args: The user's arguments before the first ``--`` or the
                first positional argument, repeated unchanged so the resumed
                run uses the same image, mounts and any server.
            resume_args: The client's own resume arguments.
        """
        logger.info("Resume with paddock, not the agent's own command:")
        logger.info(shlex.join(["paddock", *paddock_args, "--", *resume_args]))
