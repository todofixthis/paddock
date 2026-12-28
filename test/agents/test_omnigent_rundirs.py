import gc
import json
import os
import re
import stat
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from paddock.agents.omnigent.api import Login
from paddock.agents.omnigent.rundirs import (
    DockerMountCheck,
    HostIdentity,
    RunDirectories,
)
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


# The ids ``docker ps -q`` prints for two running containers.
CONTAINER_IDS = "706fd8493160\n1f0c2b6a9d3e\n"

INSPECT_FORMAT = "{{json .HostConfig.Binds}}"


def _answer(returncode: int, stdout: str = "") -> subprocess.CompletedProcess[str]:
    """What one ``docker`` command returned."""
    return subprocess.CompletedProcess(
        [], returncode, stdout=stdout, stderr="daemon-detail"
    )


def _binds(*containers: list[str] | None) -> subprocess.CompletedProcess[str]:
    """``docker inspect`` printing each container's binds, one line each."""
    return _answer(0, "".join(f"{json.dumps(binds)}\n" for binds in containers))


def _docker(
    mocker: MockerFixture, *answers: subprocess.CompletedProcess[str]
) -> MagicMock:
    """Patch ``subprocess.run`` to give each ``docker`` command its answer in turn."""
    return mocker.patch("subprocess.run", side_effect=list(answers))


def test_the_default_check_is_free_when_no_container_runs(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """With nothing running, ``docker ps`` is the only command and nothing is mounted."""
    run = _docker(mocker, _answer(0, "\n"))
    assert DockerMountCheck()(tmp_path) is False
    assert [call.args[0] for call in run.call_args_list] == [["docker", "ps", "-q"]]


def test_the_default_check_inspects_every_running_container_at_once(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """One ``docker inspect`` reads the binds paddock passed, for every container."""
    run = _docker(mocker, _answer(0, CONTAINER_IDS), _binds(None, None))
    DockerMountCheck()(tmp_path)
    assert [call.args[0] for call in run.call_args_list] == [
        ["docker", "ps", "-q"],
        [
            "docker",
            "inspect",
            "--format",
            INSPECT_FORMAT,
            "706fd8493160",
            "1f0c2b6a9d3e",
        ],
    ]


def test_the_default_check_reads_a_bind_of_the_directory_as_mounted(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A bind whose host part is the directory, with or without a mode, is a mount."""
    _docker(
        mocker,
        _answer(0, CONTAINER_IDS),
        _binds(["paddock-client-claude-config:/root/.claude:rw"], [f"{tmp_path}:/m"]),
        _answer(0, CONTAINER_IDS),
        _binds(None, ["/elsewhere:/e:ro", f"{tmp_path}:/root/.omnigent:rw"]),
    )
    assert DockerMountCheck()(tmp_path) is True
    assert DockerMountCheck()(tmp_path) is True


def test_the_default_check_matches_the_host_path_exactly(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A sibling, the parent, a child and a container path are not the directory."""
    directory = tmp_path / "runs" / "1"
    _docker(
        mocker,
        _answer(0, CONTAINER_IDS),
        _binds(
            [f"{directory}0:/root/.omnigent:rw", f"{directory.parent}:/runs"],
            [f"{directory}/child:/c:ro", f"/elsewhere:{directory}:rw"],
        ),
    )
    assert DockerMountCheck()(directory) is False


def test_the_default_check_reads_containers_without_binds_as_free(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A container started with no ``-v`` reports null binds, or none, and no mount."""
    _docker(mocker, _answer(0, CONTAINER_IDS), _binds(None, []))
    assert DockerMountCheck()(tmp_path) is False


def test_the_default_check_stops_the_run_when_docker_ps_fails(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A non-zero exit is an error naming the command, never a free directory."""
    _docker(mocker, _answer(1))
    with pytest.raises(PaddockEnvironmentError) as exc:
        DockerMountCheck()(tmp_path)
    assert str(exc.value) == (
        "[agent.server] paddock cannot tell whether a running container uses "
        f"{tmp_path}: docker ps exited with status 1."
    )


def test_the_default_check_looks_again_when_a_container_has_gone(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """An inspect failed by a container that stopped is repeated on a new listing."""
    run = _docker(
        mocker,
        _answer(0, CONTAINER_IDS),
        _answer(1, "null\n"),
        _answer(0, "1f0c2b6a9d3e\n"),
        _binds([f"{tmp_path}:/root/.omnigent:rw"]),
    )
    assert DockerMountCheck()(tmp_path) is True
    assert run.call_args_list[-1].args[0][-2:] == [INSPECT_FORMAT, "1f0c2b6a9d3e"]


def test_the_default_check_stops_the_run_when_docker_inspect_keeps_failing(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A second failed inspect is an error, and its partial output is not trusted."""
    run = _docker(
        mocker,
        _answer(0, CONTAINER_IDS),
        _answer(125),
        _answer(0, CONTAINER_IDS),
        _answer(125, "null\n"),
    )
    with pytest.raises(PaddockEnvironmentError) as exc:
        DockerMountCheck()(tmp_path)
    assert str(exc.value) == (
        "[agent.server] paddock cannot tell whether a running container uses "
        f"{tmp_path}: docker inspect exited with status 125."
    )
    assert run.call_count == 4


def test_the_default_check_says_when_docker_is_not_installed(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """A missing ``docker`` binary is reported as that, not as a file error."""
    mocker.patch(
        "subprocess.run",
        side_effect=FileNotFoundError(2, "No such file or directory", "docker"),
    )
    with pytest.raises(PaddockEnvironmentError) as exc:
        DockerMountCheck()(tmp_path)
    assert str(exc.value) == "[docker] docker was not found on PATH."


def test_run_directories_use_the_docker_check_by_default(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    """With no check injected, a directory docker reports mounted is skipped."""
    _docker(
        mocker,
        _answer(0, CONTAINER_IDS),
        _binds([f"{tmp_path / 'runs' / '1'}:/root/.omnigent:rw"], None),
        _answer(0, ""),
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


# A host ID in the form Omnigent and paddock store it.
HOST_ID = "a1b2c3d4e5f67890abcdef1234567890"


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    """The run directory ``runs/1``, which exists and is empty."""
    directory = tmp_path / "runs" / "1"
    directory.mkdir(parents=True)
    return directory


def _identity_file(run_dir: Path) -> Path:
    """Where paddock keeps a run directory's identity: beside it."""
    return run_dir.parent / f"{run_dir.name}.host.json"


def _write_config(run_dir: Path, host_id: str) -> None:
    """Give a run directory the ``config.yaml`` an older run's client wrote."""
    (run_dir / "config.yaml").write_text(f"host:\n  host_id: {host_id}\n  name: old\n")


@pytest.mark.usefixtures("open_umask")
def test_identity_is_created_once_and_read_back(run_dir: Path) -> None:
    """A run directory keeps one identity, in a private file it does not hold."""
    identity = RunDirectories.identity(run_dir)
    assert RunDirectories.identity(run_dir) == identity
    assert re.fullmatch(r"[0-9a-f]{32}", identity.host_id)
    assert identity.name == "paddock-1"
    assert stat.S_IMODE(_identity_file(run_dir).stat().st_mode) == 0o600
    assert list(run_dir.iterdir()) == []


def test_identity_differs_between_run_directories(run_dir: Path) -> None:
    """Two run directories are two hosts, each named after its directory."""
    other = run_dir.with_name("2")
    other.mkdir()
    first, second = RunDirectories.identity(run_dir), RunDirectories.identity(other)
    assert first.host_id != second.host_id
    assert (first.name, second.name) == ("paddock-1", "paddock-2")


@pytest.mark.parametrize(
    "written",
    [
        HOST_ID,
        f"'{HOST_ID}'",
        f'"{HOST_ID}"',
        str(uuid.UUID(HOST_ID)),
        f"host_{HOST_ID}",
        HOST_ID.upper(),
    ],
    ids=["plain", "single-quoted", "double-quoted", "dashed", "prefixed", "upper-case"],
)
def test_identity_keeps_the_host_id_of_an_existing_config(
    run_dir: Path, written: str
) -> None:
    """A directory already registered as a host keeps that ID, in its bare form."""
    _write_config(run_dir, written)
    assert RunDirectories.identity(run_dir) == HostIdentity(HOST_ID, "paddock-1")


def test_identity_finds_the_host_id_among_other_settings(run_dir: Path) -> None:
    """Other blocks, comments and blank lines around ``host_id`` do not hide it."""
    (run_dir / "config.yaml").write_text(
        "# mine\nauth:\n  host_id: 00000000000000000000000000000000\n"
        "host:  # this machine\n  browser:\n    mode: x\n\n# note\n"
        f"  host_id: {HOST_ID}  # keep"
    )
    assert RunDirectories.identity(run_dir).host_id == HOST_ID


def test_identity_prefers_the_blocks_own_host_id_to_a_nested_one(
    run_dir: Path,
) -> None:
    """A deeper ``host_id`` before the block's own is passed over for it."""
    (run_dir / "config.yaml").write_text(
        "host:\n  # moved\n  previous:\n"
        "    host_id: 00000000000000000000000000000000\n"
        f"  host_id: {HOST_ID}\n"
    )
    assert RunDirectories.identity(run_dir).host_id == HOST_ID


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"host: {}\n",
        b"host:\n  host_id: my-laptop\n",
        f"host:\n  name: old\nhost_id: {HOST_ID}\n".encode(),
        f"host:\n  name: old\nother:\n  host_id: {HOST_ID}\n".encode(),
        f"host:\n  previous:\n    host_id: {HOST_ID}\n".encode(),
        f"host:\n    # note\n  previous:\n    host_id: {HOST_ID}\n".encode(),
        f"host:\n  note: |\n    host_id: {HOST_ID}\n  name: old\n".encode(),
        f"host:\n  host_id: {HOST_ID}\n  name: \xff\n".encode("latin-1"),
        None,
    ],
    ids=[
        "empty",
        "empty-block",
        "not-a-uuid",
        "top-level",
        "another-block",
        "nested",
        "nested-as-deep-as-a-comment",
        "block-scalar",
        "invalid-utf-8",
        "a-directory",
    ],
)
def test_identity_ignores_a_config_it_cannot_read(
    run_dir: Path, content: bytes | None
) -> None:
    """A config that yields no host ID, or cannot be read, gives a new one."""
    config = run_dir / "config.yaml"
    if content is None:
        config.mkdir()
    else:
        config.write_bytes(content)
    identity = RunDirectories.identity(run_dir)
    assert re.fullmatch(r"[0-9a-f]{32}", identity.host_id)
    assert identity.host_id != HOST_ID


@pytest.mark.parametrize(
    "content",
    [b"{", b"[]", b'{"host_id": "zz", "name": "x"}', b'{"host_id": 1}', b"\xff"],
    ids=["half-written", "a-list", "not-a-uuid", "not-a-string", "invalid-utf-8"],
)
def test_identity_rebuilds_a_corrupt_file(run_dir: Path, content: bytes) -> None:
    """A damaged identity file is replaced by a valid one, which then holds."""
    _identity_file(run_dir).write_bytes(content)
    identity = RunDirectories.identity(run_dir)
    assert re.fullmatch(r"[0-9a-f]{32}", identity.host_id)
    assert json.loads(_identity_file(run_dir).read_text()) == {
        "host_id": identity.host_id,
        "name": "paddock-1",
    }


@pytest.mark.parametrize("has_config", [False, True], ids=["new", "from-the-config"])
def test_identity_rebuilds_a_file_it_cannot_read(
    run_dir: Path, has_config: bool
) -> None:
    """An unreadable file is replaced as a damaged one is, by the old config's ID."""
    if has_config:
        _write_config(run_dir, HOST_ID)
    path = _identity_file(run_dir)
    # Even root cannot read a symbolic link to itself.
    path.symlink_to(path)
    identity = RunDirectories.identity(run_dir)
    assert (identity.host_id == HOST_ID) is has_config
    assert identity.name == "paddock-1"
    assert not path.is_symlink()
    assert RunDirectories.identity(run_dir) == identity


def test_identity_file_wins_over_the_config(run_dir: Path) -> None:
    """Once paddock has an identity, a client's own config does not change it."""
    identity = RunDirectories.identity(run_dir)
    _write_config(run_dir, HOST_ID)
    assert RunDirectories.identity(run_dir) == identity


def test_identity_name_follows_the_directory_not_the_file(run_dir: Path) -> None:
    """A name edited in the file is put back, and the host ID is kept."""
    _identity_file(run_dir).write_text(
        json.dumps({"host_id": HOST_ID, "name": "other"})
    )
    assert RunDirectories.identity(run_dir) == HostIdentity(HOST_ID, "paddock-1")
    assert json.loads(_identity_file(run_dir).read_text())["name"] == "paddock-1"


@pytest.mark.usefixtures("open_umask")
def test_shared_config_is_one_private_directory(tmp_path: Path) -> None:
    """Every instance names the same directory, 0700 under any umask."""
    shared = RunDirectories(tmp_path, _never_mounted).shared_config()
    assert shared == tmp_path / "config"
    assert stat.S_IMODE(shared.stat().st_mode) == 0o700
    (shared / "config.yaml").write_text("kept")
    assert RunDirectories(tmp_path, _never_mounted).shared_config() == shared
    assert (shared / "config.yaml").read_text() == "kept"
