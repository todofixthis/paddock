import gc
import json
import os
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from paddock.agents.omnigent.api import Login
from paddock.agents.omnigent.rundirs import DockerMountCheck, RunDirectories
from paddock.config.errors import PaddockEnvironmentError

# The URL a client in a container is given for the server.
CONTAINER_URL = "http://paddock-server-omnigent:8000"

LOGIN = Login(
    token="the-token",
    user_id="paddock",
    expires_in=28800,
    refresh_token="the-refresh-token",
)


def _never_mounted(directory: Path) -> bool:
    """A mounted-check for a host on which no container runs."""
    return False


class _MountedCheck:
    """A mounted-check reporting the directories it was given as mounted."""

    def __init__(self, *mounted: Path) -> None:
        self._mounted = mounted

    def __call__(self, directory: Path) -> bool:
        return directory in self._mounted


def _refuses_to_check(directory: Path) -> bool:
    """A mounted-check on a host whose Docker daemon gives no answer."""
    raise PaddockEnvironmentError("docker ps failed")


@pytest.fixture
def open_umask() -> Iterator[None]:
    """A umask that masks nothing, restored when the test ends."""
    previous = os.umask(0)
    yield
    os.umask(previous)


def test_the_first_run_takes_directory_one(tmp_path: Path) -> None:
    """On an empty state directory the lowest number, 1, is taken and exists."""
    directories = RunDirectories(tmp_path, _never_mounted)
    assert directories.take() == tmp_path / "runs" / "1"
    assert (tmp_path / "runs" / "1").is_dir()


@pytest.mark.usefixtures("open_umask")
def test_run_directories_are_private_to_the_user(tmp_path: Path) -> None:
    """The directory and the one above it are 0700 under any umask."""
    run_dir = RunDirectories(tmp_path, _never_mounted).take()
    assert stat.S_IMODE(run_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(run_dir.parent.stat().st_mode) == 0o700


def test_the_lock_file_is_outside_the_directory_mounted(tmp_path: Path) -> None:
    """A client's mount holds nothing of paddock's but what paddock writes there."""
    run_dir = RunDirectories(tmp_path, _never_mounted).take()
    assert list(run_dir.iterdir()) == []
    assert (tmp_path / "runs" / "1.lock").is_file()


def test_a_second_run_takes_the_next_directory(tmp_path: Path) -> None:
    """While one instance holds directory 1, another is given directory 2."""
    first = RunDirectories(tmp_path, _never_mounted)
    second = RunDirectories(tmp_path, _never_mounted)
    assert first.take() == tmp_path / "runs" / "1"
    assert second.take() == tmp_path / "runs" / "2"


def test_closing_an_instance_frees_its_directory(tmp_path: Path) -> None:
    """Once the holder's lock file is closed, the lowest number is reused."""
    first = RunDirectories(tmp_path, _never_mounted)
    second = RunDirectories(tmp_path, _never_mounted)
    first.take()
    second.take()
    first.close()
    assert RunDirectories(tmp_path, _never_mounted).take() == tmp_path / "runs" / "1"


def test_dropping_an_instance_frees_its_directory(tmp_path: Path) -> None:
    """The lock lasts only as long as the instance the caller keeps."""
    first = RunDirectories(tmp_path, _never_mounted)
    first.take()
    del first
    gc.collect()
    assert RunDirectories(tmp_path, _never_mounted).take() == tmp_path / "runs" / "1"


def test_one_instance_can_hold_several_directories(tmp_path: Path) -> None:
    """A second take on the same instance keeps the first directory locked."""
    directories = RunDirectories(tmp_path, _never_mounted)
    assert directories.take() == tmp_path / "runs" / "1"
    assert directories.take() == tmp_path / "runs" / "2"
    assert RunDirectories(tmp_path, _never_mounted).take() == tmp_path / "runs" / "3"


def test_a_directory_a_running_container_mounts_is_skipped(tmp_path: Path) -> None:
    """An unlocked directory whose container outlived its paddock is not reused."""
    mounted = _MountedCheck(tmp_path / "runs" / "1")
    assert RunDirectories(tmp_path, mounted).take() == tmp_path / "runs" / "2"


def test_a_skipped_directory_is_not_left_locked(tmp_path: Path) -> None:
    """A mounted directory's lock is released, for the run after its container."""
    skipping = RunDirectories(tmp_path, _MountedCheck(tmp_path / "runs" / "1"))
    skipping.take()
    assert RunDirectories(tmp_path, _never_mounted).take() == tmp_path / "runs" / "1"


def test_a_failed_mounted_check_stops_the_run_holding_nothing(tmp_path: Path) -> None:
    """An error from the check propagates, and no directory stays locked."""
    failing = RunDirectories(tmp_path, _refuses_to_check)
    with pytest.raises(PaddockEnvironmentError):
        failing.take()
    assert RunDirectories(tmp_path, _never_mounted).take() == tmp_path / "runs" / "1"


def _docker_ps(mocker: MockerFixture, returncode: int, stdout: str) -> None:
    """Patch ``subprocess.run`` to answer as ``docker ps`` would."""
    mocker.patch(
        "subprocess.run",
        return_value=subprocess.CompletedProcess(
            [], returncode, stdout=stdout, stderr="daemon-detail"
        ),
    )


def test_the_default_check_asks_docker_for_the_exact_directory(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """The filter is the host path as given, which is what docker matches."""
    run = mocker.patch(
        "subprocess.run",
        return_value=subprocess.CompletedProcess([], 0, stdout="", stderr=""),
    )
    DockerMountCheck()(tmp_path / "runs" / "1")
    assert run.call_args.args[0] == [
        "docker",
        "ps",
        "-q",
        "--filter",
        f"volume={tmp_path / 'runs' / '1'}",
    ]


def test_the_default_check_reads_output_as_mounted(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A container id in the output means a running container has the mount."""
    _docker_ps(mocker, 0, "706fd8493160\n")
    assert DockerMountCheck()(tmp_path) is True


def test_the_default_check_reads_no_output_as_free(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """No container id means no running container has the mount."""
    _docker_ps(mocker, 0, "\n")
    assert DockerMountCheck()(tmp_path) is False


def test_the_default_check_stops_the_run_when_docker_fails(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A non-zero exit is an error, never read as a free directory."""
    _docker_ps(mocker, 1, "")
    with pytest.raises(PaddockEnvironmentError, match="docker ps"):
        DockerMountCheck()(tmp_path)


def test_run_directories_use_the_docker_check_by_default(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """With no check injected, a directory docker reports mounted is skipped."""
    mocker.patch(
        "subprocess.run",
        side_effect=[
            subprocess.CompletedProcess([], 0, stdout="706fd8493160\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="", stderr=""),
        ],
    )
    assert RunDirectories(tmp_path).take() == tmp_path / "runs" / "2"


def _tokens(run_dir: Path) -> dict[str, dict[str, object]]:
    """The token file's content."""
    content: dict[str, dict[str, object]] = json.loads(
        (run_dir / "auth_tokens.json").read_text()
    )
    return content


def test_write_token_builds_omnigents_token_file(tmp_path: Path) -> None:
    """The file holds one entry, under the URL given, with an absolute expiry."""
    RunDirectories.write_token(tmp_path, CONTAINER_URL, LOGIN, 1_800_000_000.9)
    assert _tokens(tmp_path) == {
        CONTAINER_URL: {
            "expires_at": 1_800_028_800,
            "refresh_token": "the-refresh-token",
            "token": "the-token",
            "user_id": "paddock",
        }
    }


def test_write_token_keys_by_the_url_as_omnigent_normalises_it(
    tmp_path: Path,
) -> None:
    """A trailing slash is dropped, since the client looks the entry up without."""
    RunDirectories.write_token(tmp_path, CONTAINER_URL + "/", LOGIN, 0.0)
    assert list(_tokens(tmp_path)) == [CONTAINER_URL]


def test_write_token_omits_a_refresh_token_it_was_not_given(tmp_path: Path) -> None:
    """A login without a refresh token writes no such key, rather than a null."""
    login = Login(
        token="the-token", user_id="paddock", expires_in=60, refresh_token=None
    )
    RunDirectories.write_token(tmp_path, CONTAINER_URL, login, 0.0)
    assert "refresh_token" not in _tokens(tmp_path)[CONTAINER_URL]


def test_write_token_replaces_a_file_it_could_not_write(tmp_path: Path) -> None:
    """An old read-only file with another server's entry is replaced whole."""
    old = tmp_path / "auth_tokens.json"
    old.write_text(json.dumps({"http://other:1": {"token": "stale"}}))
    old.chmod(0o400)
    RunDirectories.write_token(tmp_path, CONTAINER_URL, LOGIN, 0.0)
    assert list(_tokens(tmp_path)) == [CONTAINER_URL]


@pytest.mark.usefixtures("open_umask")
def test_write_token_keeps_the_file_private_and_the_rest_alone(
    tmp_path: Path,
) -> None:
    """The token file is 0600, and the client's other files are untouched."""
    (tmp_path / "host_id").write_text("kept")
    RunDirectories.write_token(tmp_path, CONTAINER_URL, LOGIN, 0.0)
    assert stat.S_IMODE((tmp_path / "auth_tokens.json").stat().st_mode) == 0o600
    assert sorted(p.name for p in tmp_path.iterdir()) == ["auth_tokens.json", "host_id"]
    assert (tmp_path / "host_id").read_text() == "kept"
