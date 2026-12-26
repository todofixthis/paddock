import uuid
from pathlib import Path

import pytest

from paddock.agents import FinishedRun
from paddock.agents.claude import ClaudeAgent
from paddock.config.filters import VolumeSpec

# A session ID as Claude Code writes one: a UUID in lower case.
SESSION_ID = "0d5c1f0e-6f0b-4c57-9d0a-3b1f6a52c7e4"


def test_get_volumes_mounts_claude_json_when_present(tmp_path: Path) -> None:
    (tmp_path / ".claude.json").write_text("{}")

    volumes = ClaudeAgent().get_volumes()

    assert volumes[str(tmp_path / ".claude.json")] == VolumeSpec(
        "/root/.claude.json", "rw"
    )


def test_get_volumes_skips_claude_json_when_absent(tmp_path: Path) -> None:
    # Docker's -v creates a missing source path as a directory, which would
    # leave a directory where the host's Claude Code expects its config file.
    volumes = ClaudeAgent().get_volumes()

    assert str(tmp_path / ".claude.json") not in volumes


def test_get_volumes_skips_claude_json_when_not_a_file(tmp_path: Path) -> None:
    # Guards against widening is_file() to exists(): a directory is not a
    # config file Claude Code can read.
    (tmp_path / ".claude.json").mkdir()

    volumes = ClaudeAgent().get_volumes()

    assert str(tmp_path / ".claude.json") not in volumes


def test_get_volumes_always_mounts_claude_dir(tmp_path: Path) -> None:
    volumes = ClaudeAgent().get_volumes()

    assert volumes[str(tmp_path / ".claude")] == VolumeSpec("/root/.claude", "rw")


def _write_transcript(home: Path, session_id: str) -> None:
    """Save an empty transcript where Claude Code keeps one for a project."""
    project_dir = home / ".claude" / "projects" / "-some-project"
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / f"{session_id}.jsonl").write_text("{}\n")


def _finished_run(tmp_path: Path) -> FinishedRun:
    """A finished run with no server, for ``get_resume_args``."""
    return FinishedRun(agent_args=(), connection=None, started_at=0.0, workdir=tmp_path)


@pytest.mark.parametrize(
    "user_args",
    [
        [],
        ["-p", "hi"],
        ["-n", "my run"],
        ["-d"],
        ["-w"],
        ["-v"],
        ["--verbose", "fix it"],
        # Only a lower-case word in first place can be a subcommand.
        ["fix this bug"],
        ["Fix"],
        ["--verbose", "rm"],
    ],
)
def test_run_args_pass_a_fresh_session_id(user_args: list[str]) -> None:
    """Arguments choosing no session give ["--session-id", <uuid4 string>]."""
    args = ClaudeAgent().get_run_args(user_args)

    assert args[0] == "--session-id"
    assert str(uuid.UUID(args[1], version=4)) == args[1]
    assert len(args) == 2


@pytest.mark.parametrize(
    "user_args",
    [
        ["--resume", "x"],
        ["--resume=x"],
        ["-r", "x"],
        ["--continue"],
        ["-c"],
        ["--session-id", "x"],
        ["--session-id=x"],
        ["--from-pr", "1"],
        ["--teleport", "x"],
    ],
)
def test_run_args_add_nothing_when_the_user_chose_a_session(
    user_args: list[str],
) -> None:
    """A session flag in either form means get_run_args returns []."""
    assert ClaudeAgent().get_run_args(user_args) == []


@pytest.mark.parametrize(
    "user_args",
    [
        ["attach", SESSION_ID],
        ["kill", SESSION_ID],
        ["logs", SESSION_ID],
        ["respawn", SESSION_ID],
        ["rm", SESSION_ID],
        ["stop", SESSION_ID],
        ["mcp", "list"],
        ["remote-control"],
        ["hi"],
        ["hi", "--resume", SESSION_ID],
        ["--background", "hi"],
        ["--bg", "hi"],
        ["--bg=hi"],
        ["--cloud"],
        ["--cloud", "hi"],
        ["--cloud=hi"],
        ["--environment", "ccpool_1"],
        ["--environment=ccpool_1"],
        ["--pool", "ccpool_1"],
        ["--pool=ccpool_1"],
        ["--bg", "--resume", SESSION_ID],
        ["--resume", SESSION_ID, "--cloud"],
        ["--environment=ccpool_1", f"--resume={SESSION_ID}"],
    ],
)
def test_run_args_add_nothing_where_no_generated_id_can_go(
    tmp_path: Path, user_args: list[str]
) -> None:
    """A leading bare word or a flag that bars an ID gives [] and no hint."""
    agent = ClaudeAgent()
    earlier_id = agent.get_run_args([])[1]
    _write_transcript(tmp_path, earlier_id)
    _write_transcript(tmp_path, SESSION_ID)

    assert agent.get_run_args(user_args) == []
    assert agent.get_resume_args(_finished_run(tmp_path)) is None


def test_resume_args_name_the_session_once_its_transcript_exists(
    tmp_path: Path,
) -> None:
    """A saved transcript for the session makes get_resume_args name it."""
    agent = ClaudeAgent()
    session_id = agent.get_run_args([])[1]
    _write_transcript(tmp_path, session_id)

    assert agent.get_resume_args(_finished_run(tmp_path)) == [
        "--resume",
        session_id,
    ]


def test_resume_args_are_none_without_a_transcript(tmp_path: Path) -> None:
    """With no transcript saved, get_resume_args returns None."""
    agent = ClaudeAgent()
    agent.get_run_args([])

    assert agent.get_resume_args(_finished_run(tmp_path)) is None


@pytest.mark.parametrize(
    "user_args",
    [
        ["--resume", SESSION_ID],
        ["-r", SESSION_ID],
        [f"--resume={SESSION_ID}"],
        ["--session-id", SESSION_ID],
        [f"--session-id={SESSION_ID}"],
        ["--verbose", "--resume", SESSION_ID, "fix it"],
        ["--resume", SESSION_ID.upper()],
    ],
)
def test_resume_args_repeat_a_session_id_the_user_passed(
    tmp_path: Path, user_args: list[str]
) -> None:
    """A lone session flag naming a UUID adds nothing and is hinted again."""
    agent = ClaudeAgent()
    _write_transcript(tmp_path, SESSION_ID)

    assert agent.get_run_args(user_args) == []
    assert agent.get_resume_args(_finished_run(tmp_path)) == ["--resume", SESSION_ID]


@pytest.mark.parametrize(
    "user_args",
    [
        ["--resume"],
        ["--resume", "my session"],
        ["--resume", "*"],
        ["--resume", SESSION_ID.replace("-", "")],
        # Claude Code reads the value of ``-r=<ID>`` as ``=<ID>``.
        [f"-r={SESSION_ID}"],
        ["--resume", SESSION_ID, "--fork-session"],
        ["--fork-session", f"--resume={SESSION_ID}"],
        ["--continue", "--resume", SESSION_ID],
        ["--resume", SESSION_ID, "--resume", SESSION_ID],
        ["--from-pr", "12"],
        ["--teleport", SESSION_ID],
        ["-c"],
        # Claude Code takes a short flag's value, or more short flags, in the
        # same argument.
        [f"-r{SESSION_ID}"],
        ["-cp", "hi"],
        ["-pc", "hi"],
        ["-cp", "--resume", SESSION_ID],
        # Read as ``-r`` though it is ``-n refactor``, which costs the hint.
        ["-nrefactor"],
    ],
)
def test_resume_args_are_none_when_the_users_session_is_unclear(
    tmp_path: Path, user_args: list[str]
) -> None:
    """Arguments not naming one session outright clear any stored ID."""
    agent = ClaudeAgent()
    earlier_id = agent.get_run_args([])[1]
    _write_transcript(tmp_path, earlier_id)
    _write_transcript(tmp_path, SESSION_ID)

    assert agent.get_run_args(user_args) == []
    assert agent.get_resume_args(_finished_run(tmp_path)) is None


def test_resume_args_are_none_when_the_users_session_has_no_transcript(
    tmp_path: Path,
) -> None:
    """A session ID the user passed still needs a saved transcript."""
    agent = ClaudeAgent()
    agent.get_run_args(["--resume", SESSION_ID])

    assert agent.get_resume_args(_finished_run(tmp_path)) is None
