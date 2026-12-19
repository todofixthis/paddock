import uuid
from pathlib import Path

import pytest

from paddock.agents import FinishedRun
from paddock.agents.claude import ClaudeAgent
from paddock.config.filters import VolumeSpec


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
    project_dir.mkdir(parents=True)
    (project_dir / f"{session_id}.jsonl").write_text("{}\n")


def _finished_run(tmp_path: Path) -> FinishedRun:
    """A finished run with no server, for ``get_resume_args``."""
    return FinishedRun(agent_args=(), connection=None, started_at=0.0, workdir=tmp_path)


def test_run_args_pass_a_fresh_session_id() -> None:
    """get_run_args returns ["--session-id", <uuid4 string>]."""
    args = ClaudeAgent().get_run_args([])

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


def test_resume_args_name_the_session_once_its_transcript_exists(
    tmp_path: Path,
) -> None:
    """With a transcript for the session under the isolated $HOME, get_resume_args returns ["--resume", uuid]."""
    agent = ClaudeAgent()
    session_id = agent.get_run_args([])[1]
    _write_transcript(tmp_path, session_id)

    assert agent.get_resume_args(_finished_run(tmp_path)) == [
        "--resume",
        session_id,
    ]


def test_resume_args_are_none_without_a_transcript(tmp_path: Path) -> None:
    """After get_run_args([]), with no transcript saved, get_resume_args returns None."""
    agent = ClaudeAgent()
    agent.get_run_args([])

    assert agent.get_resume_args(_finished_run(tmp_path)) is None


def test_resume_args_are_none_when_the_user_chose_a_session(
    tmp_path: Path,
) -> None:
    """After get_run_args(["--resume", "x"]), with a transcript for another UUID present, get_resume_args returns None."""
    agent = ClaudeAgent()
    agent.get_run_args(["--resume", "x"])
    _write_transcript(tmp_path, str(uuid.uuid4()))

    assert agent.get_resume_args(_finished_run(tmp_path)) is None
