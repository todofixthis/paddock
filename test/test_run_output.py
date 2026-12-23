"""Tests for the markers and resume hint paddock logs around a client's run."""

import logging
import shlex

import pytest

from paddock.run_output import RunOutput


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The messages the ``paddock`` logger emitted, in order."""
    return [r.getMessage() for r in caplog.records if r.name == "paddock"]


def test_started_marks_the_agent_start(caplog: pytest.LogCaptureFixture) -> None:
    """The start marker names the agent key after a fixed prefix tests can match."""
    with caplog.at_level(logging.INFO, logger="paddock"):
        RunOutput.started("opencode")
    assert _messages(caplog) == ["▶️ paddock: opencode started"]


def test_exited_marks_the_agent_exit_code(caplog: pytest.LogCaptureFixture) -> None:
    """The end marker names the agent key and the client's exit code."""
    with caplog.at_level(logging.INFO, logger="paddock"):
        RunOutput.exited("opencode", 3)
    assert _messages(caplog) == ["⏹️ paddock: opencode exited with code 3"]


def test_resume_hint_prints_the_paddock_command_last(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The hint is two lines: a label, then paddock's own arguments, '--' and the resume arguments."""
    with caplog.at_level(logging.INFO, logger="paddock"):
        RunOutput.resume_hint(["--agent", "opencode"], ["-s", "ses_1"])
    assert _messages(caplog) == [
        "Resume with paddock, not the agent's own command:",
        "paddock --agent opencode -- -s ses_1",
    ]


def test_resume_hint_quotes_arguments_that_need_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A user argument with a space pastes back as one argument."""
    with caplog.at_level(logging.INFO, logger="paddock"):
        RunOutput.resume_hint(["--volume", "/a b:/c"], ["-s", "x"])
    assert shlex.split(_messages(caplog)[-1]) == [
        "paddock",
        "--volume",
        "/a b:/c",
        "--",
        "-s",
        "x",
    ]
