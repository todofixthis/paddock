import json
import re
import stat
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from pytest_mock import MockerFixture

from paddock.agents import FinishedRun, agent_registry
from paddock.agents.omnigent import (
    OMNIGENT_ADMIN_USERNAME,
    OmnigentClaudeAgent,
    OmnigentServer,
)
from paddock.agents.omnigent.api import OmnigentApi
from paddock.agents.omnigent.rundirs import RunDirectories
from paddock.agents.pairing import AgentPairing
from paddock.agents.servers import ServerConnection, server_registry
from paddock.cli import parse_args
from paddock.config.errors import PaddockEnvironmentError
from paddock.config.filters import VolumeSpec
from paddock.config.loader import ConfigLoader

from .conftest import ADMIN_PASSWORD, ADMIN_USERNAME
from .omnigent_fake import EXPIRES_IN, OmnigentFake
from .renovate_config import REPOSITORY, renovate_matches

# The URL a client in a container is given for the server.
CONTAINER_URL = "http://paddock-server-omnigent:8000"


def _connection(host_url: str, secret: str = ADMIN_PASSWORD) -> ServerConnection:
    """A connection to a server the host reaches at ``host_url``."""
    return ServerConnection(
        container_url=CONTAINER_URL,
        host_url=host_url,
        network="paddock-server-omnigent",
        secret=secret,
    )


def _never_mounted(directory: Path) -> bool:
    """A mounted-check for a host on which no container runs."""
    return False


class _MountedCheck:
    """A mounted-check that records what it is asked, and names some mounted."""

    def __init__(self, *mounted: Path) -> None:
        self.asked: list[Path] = []
        self._mounted = mounted

    def __call__(self, directory: Path) -> bool:
        self.asked.append(directory)
        return directory in self._mounted


@pytest.fixture
def state_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Paddock's Omnigent state directory, under a redirected XDG_STATE_HOME."""
    state_home = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state_home))
    return state_home / "paddock" / "omnigent"


def _host_path(mounts: Mapping[str, VolumeSpec], container_path: str) -> str:
    """The host path mounted at a container path."""
    (host_path,) = (
        host for host, spec in mounts.items() if spec.container_path == container_path
    )
    return host_path


def _run_directory(mounts: Mapping[str, VolumeSpec]) -> str:
    """The host path of the run directory among a client's mounts."""
    return _host_path(mounts, "/root/.omnigent")


def _files_under(directory: Path) -> str:
    """The name and content of every file under a directory, as one string."""
    return "\n".join(
        f"{path}\n{path.read_text()}" for path in directory.rglob("*") if path.is_file()
    )


def test_server_is_registered() -> None:
    """The ``omnigent`` entry point loads the server class."""
    assert isinstance(server_registry["omnigent"], OmnigentServer)


def test_server_identity() -> None:
    """The server listens on 8000, has a default image, and needs no workdir."""
    server = OmnigentServer()
    assert server.SERVER_KEY == "omnigent"
    assert server.PROTOCOL == "omnigent"
    assert server.CONTAINER_PORT == 8000
    assert server.DEFAULT_IMAGE is not None
    # The tag must match the client's pin, which a later test checks.
    image, _, _ = server.DEFAULT_IMAGE.rpartition(":v")
    assert image == "ghcr.io/omnigent-ai/omnigent-server"
    assert server.REQUIRES_WORKDIR_MOUNT is False


def test_server_runs_the_images_own_command() -> None:
    """No command is given, so the published image starts as it was built to."""
    assert OmnigentServer().get_command() == []


def test_server_keeps_its_database_in_a_named_volume() -> None:
    """The data directory is a named volume, and nothing comes from the host."""
    server = OmnigentServer()
    assert server.get_scratch_volumes() == {
        "paddock-server-omnigent-data": VolumeSpec("/data", "rw")
    }
    assert server.get_volumes() == {}


def test_server_env_names_the_admin_and_gives_it_the_secret() -> None:
    """The minted secret is the admin's password, under a name paddock chose."""
    assert OmnigentServer().get_env("the-minted-secret") == {
        "DATABASE_URL": "sqlite:////data/omnigent.db",
        "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD": "the-minted-secret",
        "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "paddock-admin",
    }
    assert OMNIGENT_ADMIN_USERNAME == ADMIN_USERNAME


def test_ready_when_health_answers_200(omnigent: OmnigentFake) -> None:
    """A 200 from ``GET /health`` is ready, and the probe sends no credential."""
    assert OmnigentServer().is_ready(_connection(omnigent.url)) is True
    assert omnigent.paths() == ["GET /health"]
    assert "Authorization" not in omnigent.requests[0]["headers"]


@pytest.mark.parametrize("status", [401, 404, 500, 503])
def test_not_ready_on_any_other_status(omnigent: OmnigentFake, status: int) -> None:
    """Only 200 is ready: an error status is a server that cannot take clients."""
    omnigent.failures["GET /health"] = status
    assert OmnigentServer().is_ready(_connection(omnigent.url)) is False


def test_not_ready_when_nothing_listens() -> None:
    """A refused connection is a server still starting, not an error."""
    assert OmnigentServer().is_ready(_connection("http://127.0.0.1:1")) is False


def test_client_is_registered() -> None:
    """The ``omnigent-claude`` entry point loads the client with no arguments."""
    assert isinstance(agent_registry["omnigent-claude"], OmnigentClaudeAgent)


def test_client_identity() -> None:
    """The client brings the ``omnigent`` server and speaks its protocol."""
    client = OmnigentClaudeAgent()
    assert client.AGENT_KEY == "omnigent-claude"
    assert client.DEFAULT_SERVER == "omnigent"
    assert client.PROTOCOL == OmnigentServer.PROTOCOL


def test_client_command_names_the_harness() -> None:
    """The subcommand is in the command, so ``--server`` lands after it."""
    client = OmnigentClaudeAgent()
    assert client.get_command() == ["omnigent", "claude"]
    assert client.get_server_args(_connection("http://127.0.0.1:8000")) == [
        "--server",
        CONTAINER_URL,
    ]


def test_client_build_arg() -> None:
    """A build of the bundled Dockerfile is told which agent it is for."""
    assert OmnigentClaudeAgent().get_build_args() == {"AGENT": "omnigent-claude"}


def test_client_mounts_nothing_from_the_host_by_itself() -> None:
    """Outside ``prepare_run`` no host path is mounted: the host's config is unused."""
    assert OmnigentClaudeAgent().get_volumes() == {}


@pytest.mark.parametrize("image", ["ubuntu:26.04", "another-image"])
def test_client_shares_one_claude_config_volume(image: str) -> None:
    """Claude Code's config is one named volume, whatever image the run uses."""
    assert OmnigentClaudeAgent().get_scratch_volumes(image) == {
        "paddock-client-claude-config": VolumeSpec("/root/.claude", "rw")
    }


def test_client_env_points_claude_at_the_volume_and_stops_update_checks() -> None:
    """The client's environment names the config volume and carries no secret."""
    connection = _connection("http://127.0.0.1:8000")
    assert OmnigentClaudeAgent().get_server_env(connection) == {
        "CLAUDE_CONFIG_DIR": "/root/.claude",
        "OMNIGENT_CONFIG_HOME": "/root/.omnigent-config",
        "OMNIGENT_DISABLE_KEYRING": "1",
        "OMNIGENT_NO_UPDATE_CHECK": "1",
    }


def test_prepare_run_mounts_a_run_directory_holding_the_token(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """The first run mounts ``runs/1`` at ``~/.omnigent`` with a working token."""
    before = int(time.time())
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    mounts = client.prepare_run(_connection(omnigent.url), tmp_path)
    run_dir = (state_dir / "runs" / "1").resolve()
    assert mounts == {
        str(run_dir): VolumeSpec("/root/.omnigent", "rw"),
        str((state_dir / "config").resolve()): VolumeSpec(
            "/root/.omnigent-config", "rw"
        ),
    }
    tokens = json.loads((run_dir / "auth_tokens.json").read_text())
    assert list(tokens) == [CONTAINER_URL]
    entry = tokens[CONTAINER_URL]
    assert set(entry) == {"expires_at", "refresh_token", "token", "user_id"}
    assert omnigent.tokens[entry["token"]] == "paddock"
    assert entry["user_id"] == "paddock"
    assert before + EXPIRES_IN <= entry["expires_at"] <= time.time() + EXPIRES_IN
    assert entry["refresh_token"].startswith("refresh-")


def test_prepare_run_creates_the_account_through_the_admin(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """The connection's secret is the admin password that creates ``paddock``."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    client.prepare_run(_connection(omnigent.url), tmp_path)
    assert omnigent.accounts["paddock"]["is_admin"] is False
    assert omnigent.invites_minted == 1
    stored = json.loads((state_dir / "account.json").read_text())
    assert stored["password"] == omnigent.accounts["paddock"]["password"]


def test_prepare_run_puts_no_password_in_the_mounted_directories(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """A client's mounts hold neither the admin's password nor the account's."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    mounts = client.prepare_run(_connection(omnigent.url), tmp_path)
    assert len(mounts) == 2
    account_password = omnigent.accounts["paddock"]["password"]
    content = "\n".join(_files_under(Path(mounted)) for mounted in mounts)
    assert "auth_tokens.json" in content
    assert ADMIN_PASSWORD not in content
    assert account_password not in content
    # The account's password is on the host all the same, outside the mounts.
    assert account_password in _files_under(state_dir)


def test_client_arguments_and_environment_carry_no_password(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """Neither password reaches the client's command line or its environment."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    connection = _connection(omnigent.url)
    client.prepare_run(connection, tmp_path)
    environment = client.get_server_env(connection)
    # None of the values is wrapped in ``Secret``, so each is printed as it is.
    assert all(isinstance(value, str) for value in environment.values())
    shown = f"{client.get_server_args(connection)} {environment}"
    assert ADMIN_PASSWORD not in shown
    assert omnigent.accounts["paddock"]["password"] not in shown


def test_a_second_client_gets_a_different_directory(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """The first client's lock outlives ``prepare_run``, so a second takes 2."""
    connection = _connection(omnigent.url)
    first = OmnigentClaudeAgent(is_mounted=_never_mounted)
    second = OmnigentClaudeAgent(is_mounted=_never_mounted)
    first_dir = _run_directory(first.prepare_run(connection, tmp_path))
    second_dir = _run_directory(second.prepare_run(connection, tmp_path))
    assert Path(first_dir).name == "1"
    assert Path(second_dir).name == "2"
    # Both logged in as the one account, which was created once.
    assert omnigent.invites_minted == 1


def test_prepare_run_skips_a_directory_a_container_has_mounted(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """A directory the mounted-check reports in use is passed over."""
    mounted = _MountedCheck((state_dir / "runs" / "1").resolve())
    client = OmnigentClaudeAgent(is_mounted=mounted)
    run_dir = _run_directory(client.prepare_run(_connection(omnigent.url), tmp_path))
    assert Path(run_dir).name == "2"


def test_the_mounted_check_is_asked_about_the_path_that_is_mounted(
    omnigent: OmnigentFake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through a symlinked state home, both the check and the mount get the real path."""
    real_home = tmp_path / "real"
    real_home.mkdir()
    (tmp_path / "link").symlink_to(real_home)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "link"))
    mounted = _MountedCheck()
    client = OmnigentClaudeAgent(is_mounted=mounted)
    run_dir = _run_directory(client.prepare_run(_connection(omnigent.url), tmp_path))
    real_run_dir = real_home.resolve() / "paddock" / "omnigent" / "runs" / "1"
    assert run_dir == str(real_run_dir)
    assert mounted.asked == [real_run_dir]


def test_a_symlinked_run_directory_is_checked_and_mounted_by_its_target(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """A run directory that is a symlink is asked about, and mounted, as its target."""
    target = (tmp_path / "elsewhere").resolve()
    target.mkdir()
    (state_dir / "runs").mkdir(parents=True)
    (state_dir / "runs" / "1").symlink_to(target)
    mounted = _MountedCheck()
    client = OmnigentClaudeAgent(is_mounted=mounted)
    run_dir = _run_directory(client.prepare_run(_connection(omnigent.url), tmp_path))
    assert run_dir == str(target)
    assert mounted.asked == [target]
    assert (target / "auth_tokens.json").is_file()


def test_prepare_run_names_the_identity_file_beside_a_symlinked_run_directory(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """A symlinked ``runs/1`` is still host ``paddock-1``, whatever it points to."""
    target = tmp_path / "elsewhere"
    target.mkdir()
    (state_dir / "runs").mkdir(parents=True)
    (state_dir / "runs" / "1").symlink_to(target)
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    connection = _connection(omnigent.url)
    client.prepare_run(connection, tmp_path)
    environment = client.get_server_env(connection)
    assert environment["OMNIGENT_HOST_NAME"] == "paddock-1"
    stored = json.loads((state_dir / "runs" / "1.host.json").read_text())
    assert stored["host_id"] == environment["OMNIGENT_HOST_ID"]
    assert not (tmp_path / "elsewhere.host.json").exists()


def test_prepare_run_mounts_the_shared_config(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """The config every run shares is a private directory mounted after the run's."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    mounts = client.prepare_run(_connection(omnigent.url), tmp_path)
    shared = (state_dir / "config").resolve()
    assert list(mounts.items())[1] == (
        str(shared),
        VolumeSpec("/root/.omnigent-config", "rw"),
    )
    assert stat.S_IMODE(shared.stat().st_mode) == 0o700


def test_two_prepared_clients_share_the_config_and_differ_in_identity(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """Clients running at once read one setup and register as separate hosts."""
    connection = _connection(omnigent.url)
    first = OmnigentClaudeAgent(is_mounted=_never_mounted)
    second = OmnigentClaudeAgent(is_mounted=_never_mounted)
    first_mounts = first.prepare_run(connection, tmp_path)
    second_mounts = second.prepare_run(connection, tmp_path)
    shared = "/root/.omnigent-config"
    assert _host_path(first_mounts, shared) == _host_path(second_mounts, shared)
    assert _run_directory(first_mounts) != _run_directory(second_mounts)
    assert (
        first.get_server_env(connection)["OMNIGENT_HOST_ID"]
        != second.get_server_env(connection)["OMNIGENT_HOST_ID"]
    )


def test_server_env_names_both_identity_variables_after_prepare(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """Omnigent refuses one variable alone, so the run's ID and name go together."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    connection = _connection(omnigent.url)
    client.prepare_run(connection, tmp_path)
    identity = RunDirectories.identity(state_dir / "runs" / "1")
    environment = client.get_server_env(connection)
    assert environment["OMNIGENT_HOST_ID"] == identity.host_id
    assert environment["OMNIGENT_HOST_NAME"] == identity.name


def test_server_env_names_no_identity_before_prepare() -> None:
    """A dry run, which prepares nothing, gets neither identity variable."""
    environment = OmnigentClaudeAgent().get_server_env(
        _connection("http://127.0.0.1:8000")
    )
    assert "OMNIGENT_HOST_ID" not in environment
    assert "OMNIGENT_HOST_NAME" not in environment
    assert environment["OMNIGENT_CONFIG_HOME"] == "/root/.omnigent-config"
    assert environment["OMNIGENT_DISABLE_KEYRING"] == "1"


def test_prepare_run_stops_when_the_server_refuses_the_admin(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """A secret the server does not know stops the run, and is not in the error."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    connection = _connection(omnigent.url, secret="not-the-admin-password")
    with pytest.raises(PaddockEnvironmentError) as raised:
        client.prepare_run(connection, tmp_path)
    assert "cannot sign in" in str(raised.value)
    assert "not-the-admin-password" not in str(raised.value)
    assert not (state_dir / "runs").exists()


def test_the_default_mounted_check_asks_docker(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path, mocker: MockerFixture
) -> None:
    """A client built with no arguments skips a directory docker reports bound."""
    first = (state_dir / "runs" / "1").resolve()
    mocker.patch(
        "paddock.agents.omnigent.rundirs.subprocess.run",
        side_effect=[
            subprocess.CompletedProcess([], 0, stdout="706fd8493160\n", stderr=""),
            subprocess.CompletedProcess(
                [], 0, stdout=f'["{first}:/root/.omnigent:rw"]\n', stderr=""
            ),
            subprocess.CompletedProcess([], 0, stdout="", stderr=""),
        ],
    )
    run_dir = _run_directory(
        OmnigentClaudeAgent().prepare_run(_connection(omnigent.url), tmp_path)
    )
    assert run_dir == str(first.with_name("2"))


def test_choosing_the_client_brings_its_server_and_default_image(
    tmp_path: Path,
) -> None:
    """``agents.omnigent-claude`` is a table name, and the server needs no image."""
    config_dir = tmp_path / ".config" / "paddock"
    config_dir.mkdir(parents=True)
    (config_dir / "config.toml").write_text(
        'agent = "omnigent-claude"\nimage = "i"\n'
        '[agents.omnigent-claude]\nextra_args = ["--verbose"]\n'
    )
    resolved = ConfigLoader().resolve(parse_args([]), workdir=tmp_path, environ={})
    assert resolved.agent_key == "omnigent-claude"
    assert resolved.server_key == "omnigent"
    assert resolved.extra_args == ["--verbose"]
    assert resolved.server_settings is not None
    assert resolved.server_settings.image == OmnigentServer.DEFAULT_IMAGE
    assert AgentPairing.resolve(resolved.agent_key, resolved.server_key).is_paired


def _dockerfile_pin() -> str:
    """The Omnigent release the bundled client image installs."""
    dockerfile = (REPOSITORY / "images" / "omnigent-claude.Dockerfile").read_text()
    (version,) = re.findall(r"^ARG OMNIGENT_VERSION=(\S+)$", dockerfile, re.MULTILINE)
    return str(version)


def test_the_server_image_is_the_release_the_client_image_installs() -> None:
    """A bump to one pin without the other fails here, not for a user."""
    assert OmnigentServer.DEFAULT_IMAGE is not None
    assert OmnigentServer.DEFAULT_IMAGE.rpartition(":v")[2] == _dockerfile_pin()


def test_renovate_reads_the_client_images_pins() -> None:
    """Every pin in the client's Dockerfile carries an annotation Renovate reads."""
    dockerfile = (REPOSITORY / "images" / "omnigent-claude.Dockerfile").read_text()
    pins = re.findall(r"^ARG ([A-Z_]+_VERSION)=", dockerfile, re.MULTILINE)
    matches = renovate_matches("images/omnigent-claude.Dockerfile")
    assert matches["omnigent"] == [_dockerfile_pin()]
    # ``UBUNTU_VERSION`` has no annotation: Renovate's own Dockerfile manager
    # reads the ``FROM`` line.
    assert len(matches) == len(pins) - 1


def test_renovate_reads_the_readmes_copy_of_the_omnigent_pin() -> None:
    """The README's ``OMNIGENT_VERSION`` row is bumped with the Dockerfile's pin."""
    assert renovate_matches("README.rst")["omnigent"] == [_dockerfile_pin()]


def test_renovate_bumps_the_client_and_server_pins_in_one_pull_request() -> None:
    """One package rule groups every file's copy of the PyPI release."""
    config = json.loads((REPOSITORY / "renovate.json").read_text())
    groups = [rule for rule in config["packageRules"] if "groupName" in rule]
    assert [sorted(rule["matchPackageNames"]) for rule in groups] == [["omnigent"]]


def test_prepare_run_reports_a_state_directory_it_cannot_use(
    omnigent: OmnigentFake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A state directory that cannot be made stops the run with its path."""
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    monkeypatch.setenv("XDG_STATE_HOME", str(blocker))
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    with pytest.raises(PaddockEnvironmentError) as exc:
        client.prepare_run(_connection(omnigent.url), tmp_path)
    assert str(exc.value).startswith(
        f"[agent.server] paddock cannot use its state directory under {blocker}: "
    )


def test_prepare_run_starts_with_an_identity_file_it_cannot_read(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """An unreadable identity is rebuilt, and the run gets both variables."""
    path = state_dir / "runs" / "1.host.json"
    path.parent.mkdir(parents=True)
    # Even root cannot read a symbolic link to itself.
    path.symlink_to(path)
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    connection = _connection(omnigent.url)
    client.prepare_run(connection, tmp_path)
    environment = client.get_server_env(connection)
    assert json.loads(path.read_text()) == {
        "host_id": environment["OMNIGENT_HOST_ID"],
        "name": environment["OMNIGENT_HOST_NAME"],
    }


def test_prepare_run_reports_an_identity_file_it_cannot_replace(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """A directory in the file's place cannot be renamed over, and stops the run."""
    path = state_dir / "runs" / "1.host.json"
    path.mkdir(parents=True)
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    with pytest.raises(PaddockEnvironmentError) as exc:
        client.prepare_run(_connection(omnigent.url), tmp_path)
    assert "cannot use its state directory" in str(exc.value)
    assert path.is_dir()


def test_prepare_run_does_not_blame_the_state_directory_for_a_missing_docker(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path, mocker: MockerFixture
) -> None:
    """With no ``docker`` binary the report names docker, not the state directory."""
    mocker.patch(
        "paddock.agents.omnigent.rundirs.subprocess.run",
        side_effect=FileNotFoundError(2, "No such file or directory", "docker"),
    )
    with pytest.raises(PaddockEnvironmentError) as exc:
        OmnigentClaudeAgent().prepare_run(_connection(omnigent.url), tmp_path)
    assert str(exc.value) == "[docker] docker was not found on PATH."


def _fails_without_a_reason(directory: Path) -> bool:
    """A mounted-check that raises an ``OSError`` carrying no ``strerror``."""
    raise OSError("the-error-in-full")


def test_prepare_run_reports_a_file_error_that_has_no_reason_of_its_own(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> None:
    """An ``OSError`` without ``strerror`` is shown as its text, never as ``None``."""
    client = OmnigentClaudeAgent(is_mounted=_fails_without_a_reason)
    with pytest.raises(PaddockEnvironmentError) as exc:
        client.prepare_run(_connection(omnigent.url), tmp_path)
    assert str(exc.value) == (
        "[agent.server] paddock cannot use its state directory under "
        f"{state_dir.parent.parent}: the-error-in-full"
    )


# Conversation IDs, in the server's form.
SESSION_A = "a" * 32
SESSION_B = "b" * 32

# When each run whose hint is tested started. The server's times are whole
# seconds, so the fraction must not rule out a conversation of that second.
STARTED_AT = 1_798_320_629.75


@pytest.fixture
def prepared(
    omnigent: OmnigentFake, state_dir: Path, tmp_path: Path
) -> OmnigentClaudeAgent:
    """A client whose ``prepare_run`` succeeded against the fake server."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    client.prepare_run(_connection(omnigent.url), tmp_path)
    return client


def _finished_run(url: str, *agent_args: str) -> FinishedRun:
    """A finished run with these arguments, paired with a server at ``url``."""
    return FinishedRun(
        agent_args=agent_args,
        connection=_connection(url),
        started_at=STARTED_AT,
        workdir=Path("/a-project"),
    )


def _host_id(client: OmnigentClaudeAgent) -> str:
    """The host ID a prepared client's run has."""
    environment = client.get_server_env(_connection("http://127.0.0.1:1"))
    return str(environment["OMNIGENT_HOST_ID"])


def _session_row(
    session_id: str,
    host_id: str | None,
    created_at: int = int(STARTED_AT),
    **more: Any,
) -> dict[str, Any]:
    """A conversation as the server lists it."""
    return {"id": session_id, "host_id": host_id, "created_at": created_at, **more}


def test_resume_args_name_the_run_s_new_session(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent
) -> None:
    """The one conversation created on this host in the run's first second is named."""
    omnigent.sessions = [_session_row(SESSION_A, _host_id(prepared))]
    grants = list(omnigent.refresh_grants)
    run = _finished_run(omnigent.url, "--verbose")
    assert prepared.get_resume_args(run) == ["--resume", SESSION_A]
    # The hook's login is used once, so it leaves no grant on the server.
    assert omnigent.refresh_grants == grants


@pytest.mark.parametrize("row_kind", ["another host", "no host", "older"])
def test_resume_args_ignore_other_hosts_and_older_sessions(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent, row_kind: str
) -> None:
    """Alone on the server, a conversation that is not this run's gets no hint."""
    rows = {
        "another host": _session_row(SESSION_A, "f" * 32),
        "no host": _session_row(SESSION_A, None),
        "older": _session_row(SESSION_A, _host_id(prepared), int(STARTED_AT) - 1),
    }
    omnigent.sessions = [rows[row_kind]]
    assert prepared.get_resume_args(_finished_run(omnigent.url)) is None


def test_resume_args_name_nothing_when_two_sessions_match(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent
) -> None:
    """With two new conversations on this host, no hint beats a guess."""
    omnigent.sessions = [
        _session_row(SESSION_A, _host_id(prepared)),
        _session_row(SESSION_B, _host_id(prepared), int(STARTED_AT) + 60),
    ]
    assert prepared.get_resume_args(_finished_run(omnigent.url)) is None


def test_resume_args_name_the_session_that_replaced_a_cleared_one(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent
) -> None:
    """After ``/clear`` the hint names the conversation the user ended in."""
    host_id = _host_id(prepared)
    labels = {"omnigent.claude_native.bridge_id": "bridge-1-cleared"}
    omnigent.sessions = [
        _session_row(SESSION_A, host_id, labels=labels),
        _session_row(SESSION_B, host_id, int(STARTED_AT) + 60),
    ]
    run = _finished_run(omnigent.url)
    assert prepared.get_resume_args(run) == ["--resume", SESSION_B]


@pytest.mark.parametrize(
    "agent_args",
    [
        ["--resume", SESSION_A],
        ["--resume=" + SESSION_A],
        ["-r", SESSION_A],
        ["--session", SESSION_A],
        ["--session=" + SESSION_A],
        ["--verbose", "--resume", SESSION_A, "a prompt"],
    ],
)
def test_resume_args_repeat_a_session_the_user_named(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent, agent_args: list[str]
) -> None:
    """A named conversation is hinted again, though old, elsewhere and cleared."""
    labels = {"omnigent.claude_native.bridge_id": "bridge-1-cleared"}
    omnigent.sessions = [
        _session_row(SESSION_A, "f" * 32, 1, labels=labels),
        _session_row(SESSION_B, _host_id(prepared)),
    ]
    run = _finished_run(omnigent.url, *agent_args)
    assert prepared.get_resume_args(run) == ["--resume", SESSION_A]


def test_resume_args_name_nothing_for_an_unknown_named_session(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent
) -> None:
    """An ID the server lacks gets no hint, nor does this host's new conversation."""
    omnigent.sessions = [_session_row(SESSION_B, _host_id(prepared))]
    run = _finished_run(omnigent.url, "--resume", SESSION_A)
    assert prepared.get_resume_args(run) is None


@pytest.mark.parametrize(
    "agent_args",
    [
        ["--resume"],
        ["-r", "--verbose"],
        ["-r" + SESSION_A],
        ["-r=" + SESSION_A],
        ["--resume="],
        ["--resume=", SESSION_A],
        ["--resume", ""],
        ["--resume", "--", SESSION_A],
        ["--resume", SESSION_A, "-r", SESSION_B],
        ["--session", SESSION_A, "--resume", SESSION_B],
    ],
)
def test_resume_args_name_nothing_for_the_picker_or_two_flags(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent, agent_args: list[str]
) -> None:
    """A resume flag that names no one conversation gets no hint and no lookup."""
    omnigent.sessions = [
        _session_row(SESSION_A, _host_id(prepared)),
        _session_row(SESSION_B, "f" * 32),
    ]
    before = omnigent.paths()
    run = _finished_run(omnigent.url, *agent_args)
    assert prepared.get_resume_args(run) is None
    assert omnigent.paths() == before


def test_resume_args_ignore_flags_after_a_bare_double_dash(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent
) -> None:
    """A flag Omnigent hands to Claude Code does not name the run's conversation."""
    omnigent.sessions = [
        _session_row(SESSION_A, _host_id(prepared)),
        _session_row(SESSION_B, "f" * 32),
    ]
    run = _finished_run(omnigent.url, "--", "--resume", SESSION_B)
    assert prepared.get_resume_args(run) == ["--resume", SESSION_A]


@pytest.mark.usefixtures("state_dir")
def test_resume_args_name_nothing_without_a_prepared_run(
    omnigent: OmnigentFake,
) -> None:
    """A client that never prepared a run has no host to look for, and asks nothing."""
    omnigent.sessions = [_session_row(SESSION_A, None)]
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    assert client.get_resume_args(_finished_run(omnigent.url)) is None
    assert omnigent.paths() == []


def test_resume_args_name_nothing_without_a_connection(
    prepared: OmnigentClaudeAgent,
) -> None:
    """A run that was not paired with a server has none to ask."""
    run = FinishedRun(
        agent_args=(), connection=None, started_at=STARTED_AT, workdir=Path("/a")
    )
    assert prepared.get_resume_args(run) is None


@pytest.mark.usefixtures("state_dir")
def test_resume_args_name_nothing_when_the_server_is_gone(tmp_path: Path) -> None:
    """A server that stopped during the run costs the hint, and raises nothing."""
    client = OmnigentClaudeAgent(is_mounted=_never_mounted)
    with OmnigentFake(ADMIN_USERNAME, ADMIN_PASSWORD).running() as server:
        client.prepare_run(_connection(server.url), tmp_path)
        url = server.url
    assert client.get_resume_args(_finished_run(url)) is None


def test_resume_args_give_the_server_two_seconds_a_request(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent, mocker: MockerFixture
) -> None:
    """The lookup's timeout is short, since paddock cannot exit until it ends."""
    api = mocker.patch("paddock.agents.omnigent.OmnigentApi", wraps=OmnigentApi)
    prepared.get_resume_args(_finished_run(omnigent.url))
    api.assert_called_once_with(omnigent.url, timeout=2.0)


def test_resume_args_name_nothing_when_the_reply_is_the_wrong_shape(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent
) -> None:
    """A list paddock does not understand costs the hint, and raises nothing."""
    omnigent.replies["GET /v1/sessions"] = {"data": [{"id": SESSION_A}]}
    assert prepared.get_resume_args(_finished_run(omnigent.url)) is None


def test_resume_args_name_nothing_when_the_password_file_cannot_be_read(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent, state_dir: Path
) -> None:
    """A file error on paddock's own state costs the hint, and raises nothing."""
    omnigent.sessions = [_session_row(SESSION_A, _host_id(prepared))]
    # A directory cannot be read as a file, by root either.
    (state_dir / "account.json").unlink()
    (state_dir / "account.json").mkdir()
    assert prepared.get_resume_args(_finished_run(omnigent.url)) is None


def test_resume_args_name_nothing_when_the_login_is_refused(
    omnigent: OmnigentFake, prepared: OmnigentClaudeAgent
) -> None:
    """A refused password costs the hint, never the reset that signs clients out."""
    omnigent.sessions = [_session_row(SESSION_A, _host_id(prepared))]
    omnigent.accounts["paddock"]["password"] = "changed-by-something-else"
    invites_minted = omnigent.invites_minted
    before = len(omnigent.requests)
    assert prepared.get_resume_args(_finished_run(omnigent.url)) is None
    [request] = omnigent.requests[before:]
    assert request["path"] == "/auth/login"
    assert request["body"]["username"] == "paddock"
    assert omnigent.resets == []
    assert omnigent.invites_minted == invites_minted
