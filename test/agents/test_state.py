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


def test_existing_directories_are_made_private(tmp_path: Path) -> None:
    """Directories an earlier run left wider are narrowed to 0700; the home is not."""
    directory = tmp_path / "paddock" / "omnigent"
    directory.mkdir(parents=True)
    for existing in (tmp_path, directory.parent, directory):
        existing.chmod(0o755)
    HostState.directory("omnigent", {"XDG_STATE_HOME": str(tmp_path)})
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(directory.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o755


def test_an_existing_directory_is_reused(tmp_path: Path) -> None:
    """A second call returns the same directory and keeps what is in it."""
    environ = {"XDG_STATE_HOME": str(tmp_path)}
    first = HostState.directory("omnigent", environ)
    (first / "account.json").write_text("{}")
    assert HostState.directory("omnigent", environ) == first
    assert (first / "account.json").read_text() == "{}"


@pytest.mark.usefixtures("open_umask")
def test_write_private_creates_the_file_for_the_user_alone(tmp_path: Path) -> None:
    """The file holds the text and is 0600 under a umask that would allow more."""
    path = tmp_path / "account.json"
    HostState.write_private(path, "secret")
    assert path.read_text() == "secret"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_write_private_replaces_a_read_only_file(tmp_path: Path) -> None:
    """A file the user cannot write is replaced by rename, not written into."""
    path = tmp_path / "auth_tokens.json"
    path.write_text("old")
    path.chmod(0o400)
    HostState.write_private(path, "new")
    assert path.read_text() == "new"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_write_private_leaves_nothing_else_behind(tmp_path: Path) -> None:
    """The temporary file is gone and the directory's other files are as before."""
    (tmp_path / "other").write_text("kept")
    HostState.write_private(tmp_path / "account.json", "secret")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["account.json", "other"]
    assert (tmp_path / "other").read_text() == "kept"


def test_write_private_removes_its_temporary_file_on_failure(tmp_path: Path) -> None:
    """A write that cannot be moved into place leaves no copy of the secret."""
    # A directory cannot be replaced by a file, so the rename fails.
    (tmp_path / "account.json").mkdir()
    with pytest.raises(OSError):
        HostState.write_private(tmp_path / "account.json", "secret")
    assert [p.name for p in tmp_path.iterdir()] == ["account.json"]
