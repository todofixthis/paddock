import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from paddock.agents.state import HostState


def test_directory_is_under_xdg_state_home(tmp_path: Path) -> None:
    """An absolute XDG_STATE_HOME holds paddock's state, under the name asked for."""
    state_home = tmp_path / "state"
    directory = HostState.directory("omnigent", {"XDG_STATE_HOME": str(state_home)})
    assert directory == state_home / "paddock" / "omnigent"
    assert directory.is_dir()


@pytest.mark.parametrize("environ", [{}, {"XDG_STATE_HOME": ""}])
def test_unset_or_empty_xdg_state_home_falls_back_to_home(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    """Without a usable XDG_STATE_HOME the state goes under ~/.local/state."""
    # ``isolate_environment`` redirects ``$HOME`` to ``tmp_path``.
    directory = HostState.directory("omnigent", environ)
    assert directory == tmp_path / ".local" / "state" / "paddock" / "omnigent"
    assert directory.is_dir()


def test_relative_xdg_state_home_falls_back_to_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative XDG_STATE_HOME is ignored, and nothing is created under it."""
    monkeypatch.chdir(tmp_path)
    directory = HostState.directory("omnigent", {"XDG_STATE_HOME": "relative"})
    assert directory == tmp_path / ".local" / "state" / "paddock" / "omnigent"
    assert not (tmp_path / "relative").exists()


@pytest.fixture
def open_umask() -> Iterator[None]:
    """A umask that masks nothing, restored when the test ends."""
    previous = os.umask(0)
    yield
    os.umask(previous)


@pytest.mark.usefixtures("open_umask")
def test_directory_is_private_to_the_user(tmp_path: Path) -> None:
    """The directory is created 0700 even under a umask that would allow more."""
    directory = HostState.directory("omnigent", {"XDG_STATE_HOME": str(tmp_path)})
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(directory.parent.stat().st_mode) == 0o700


def test_an_existing_directory_is_reused(tmp_path: Path) -> None:
    """A second call returns the same directory and keeps what is in it."""
    environ = {"XDG_STATE_HOME": str(tmp_path)}
    first = HostState.directory("omnigent", environ)
    (first / "account.json").write_text("{}")
    assert HostState.directory("omnigent", environ) == first
    assert (first / "account.json").read_text() == "{}"
