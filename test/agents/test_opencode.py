import base64
import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from paddock.agents import FinishedRun, agent_registry
from paddock.agents.http import LoopbackClient
from paddock.agents.opencode import OpenCodeAgent, OpenCodeServer
from paddock.agents.pairing import AgentPairing
from paddock.agents.servers import ServerConnection, server_registry
from paddock.cli import parse_args
from paddock.config.errors import PaddockEnvironmentError
from paddock.config.filters import VolumeSpec
from paddock.config.loader import ConfigLoader

SECRET = "s3cr3t-s3cr3t"

# A session ID in the form OpenCode generates for itself.
SESSION_ID = "ses_4f1c2b7aZ9"


class _Info(BaseHTTPRequestHandler):
    """Answer ``GET /api/info`` as OpenCode does: 200 with the password."""

    status_when_authorised = 200
    redirect_to: str | None = None

    def do_GET(self) -> None:
        expected = "Basic " + base64.b64encode(f"opencode:{SECRET}".encode()).decode()
        if self.path == "/elsewhere":
            self.send_response(200)
        elif self.redirect_to is not None:
            self.send_response(302)
            self.send_header("Location", self.redirect_to)
        elif self.path != "/api/info":
            self.send_response(404)
        elif self.headers.get("Authorization") != expected:
            self.send_response(401)
        else:
            self.send_response(self.status_when_authorised)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        """Keep the test output clean."""


@pytest.fixture
def info_url() -> Iterator[str]:
    """A local HTTP server standing in for OpenCode's."""
    httpd = HTTPServer(("127.0.0.1", 0), _Info)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()
    _Info.status_when_authorised = 200
    _Info.redirect_to = None


def _connection(host_url: str, secret: str = SECRET) -> ServerConnection:
    return ServerConnection(
        container_url="http://paddock-server-opencode:4096",
        host_url=host_url,
        network="paddock-server-opencode",
        secret=secret,
    )


def test_server_is_registered() -> None:
    assert isinstance(server_registry["opencode"], OpenCodeServer)


def test_server_identity() -> None:
    server = OpenCodeServer()
    assert server.SERVER_KEY == "opencode"
    assert server.PROTOCOL == "opencode"
    assert server.CONTAINER_PORT == 4096
    assert server.DEFAULT_IMAGE is None
    assert server.REQUIRES_WORKDIR_MOUNT is True


def test_server_command_listens_on_every_interface() -> None:
    assert OpenCodeServer().get_command() == [
        "opencode",
        "serve",
        "--hostname",
        "0.0.0.0",
        "--port",
        "4096",
    ]


def test_server_env_sets_the_password_and_stops_self_updates() -> None:
    assert OpenCodeServer().get_env(SECRET) == {
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "OPENCODE_PASSWORD": SECRET,
    }


def test_server_state_lives_in_named_volumes() -> None:
    server = OpenCodeServer()
    assert server.get_scratch_volumes() == {
        "paddock-server-opencode-data": VolumeSpec("/root/.local/share/opencode", "rw"),
        "paddock-server-opencode-state": VolumeSpec(
            "/root/.local/state/opencode", "rw"
        ),
    }
    assert server.get_volumes() == {}


def test_server_build_arg() -> None:
    assert OpenCodeServer().get_build_args() == {"AGENT": "opencode"}


def test_ready_when_info_answers_200(info_url: str) -> None:
    assert OpenCodeServer().is_ready(_connection(info_url)) is True


def test_not_ready_while_starting(info_url: str) -> None:
    _Info.status_when_authorised = 503
    assert OpenCodeServer().is_ready(_connection(info_url)) is False


def test_not_ready_with_the_wrong_password(info_url: str) -> None:
    assert OpenCodeServer().is_ready(_connection(info_url, "wrong")) is False


def test_not_ready_when_nothing_listens() -> None:
    assert OpenCodeServer().is_ready(_connection("http://127.0.0.1:1")) is False


def test_a_redirect_is_not_ready_and_is_not_followed(info_url: str) -> None:
    """Following one would carry the password to wherever it points."""
    _Info.redirect_to = f"{info_url}/elsewhere"
    assert OpenCodeServer().is_ready(_connection(info_url)) is False


def test_a_malformed_redirect_is_not_ready(info_url: str) -> None:
    _Info.redirect_to = "http://[bad/x"
    assert OpenCodeServer().is_ready(_connection(info_url)) is False


def test_probe_ignores_the_hosts_proxy(
    info_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server is on loopback; a proxy would never reach it."""
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    assert OpenCodeServer().is_ready(_connection(info_url)) is True


def test_client_is_registered() -> None:
    assert isinstance(agent_registry["opencode"], OpenCodeAgent)


def test_client_identity() -> None:
    client = OpenCodeAgent()
    assert client.AGENT_KEY == "opencode"
    assert client.DEFAULT_SERVER == "opencode"
    assert client.PROTOCOL == OpenCodeServer.PROTOCOL


def test_client_command_and_build_arg() -> None:
    client = OpenCodeAgent()
    assert client.get_command() == ["opencode"]
    assert client.get_build_args() == {"AGENT": "opencode"}


def test_client_mounts_nothing_from_the_host() -> None:
    assert OpenCodeAgent().get_volumes() == {}


def test_client_keeps_interface_state_in_a_named_volume() -> None:
    assert OpenCodeAgent().get_scratch_volumes("any-image") == {
        "paddock-client-opencode-state": VolumeSpec("/root/.local/state/opencode", "rw")
    }


def test_client_points_at_the_server_by_flag() -> None:
    connection = _connection("http://127.0.0.1:4096")
    assert OpenCodeAgent().get_server_args(connection) == [
        "--server",
        "http://paddock-server-opencode:4096",
    ]


def test_client_takes_the_password_from_the_environment() -> None:
    connection = _connection("http://127.0.0.1:4096")
    client = OpenCodeAgent()
    assert client.get_server_env(connection) == {
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "OPENCODE_PASSWORD": SECRET,
    }
    assert SECRET not in " ".join(client.get_server_args(connection))


def test_choosing_the_client_brings_its_server(tmp_path: Path) -> None:
    """``agent = "opencode"`` resolves to the client paired with the server."""
    config_dir = tmp_path / ".config" / "paddock"
    config_dir.mkdir(parents=True)
    (config_dir / "config.toml").write_text(
        'agent = "opencode"\nimage = "i"\n[agents.opencode.server]\nimage = "i"\n'
    )
    parsed = parse_args([])
    resolved = ConfigLoader().resolve(parsed, workdir=tmp_path, environ={})
    assert resolved.agent_key == "opencode"
    assert resolved.server_key == "opencode"
    assert resolved.server_settings is not None
    pairing = AgentPairing.resolve(resolved.agent_key, resolved.server_key)
    assert pairing.is_paired


def _finished_run(connection: ServerConnection | None) -> FinishedRun:
    """A finished run paired with ``connection``, for ``get_resume_args``."""
    return FinishedRun(
        agent_args=(), connection=connection, started_at=0.0, workdir=Path("/work")
    )


@pytest.mark.parametrize(
    "user_args",
    [
        [],
        ["--auto"],
        ["-p", "models"],
        ["-p", ""],
        ["--prompt", "say hi"],
        ["--prompt="],
        ["--prompt=say hi"],
        ["--auto", "-p", "a", "--auto", "-p", "b"],
    ],
)
def test_run_args_pass_a_fresh_session_id(user_args: list[str]) -> None:
    """Interface flags give a new ID; a prompt's value is no subcommand."""
    args = OpenCodeAgent().get_run_args(user_args)

    assert args[0] == "-s"
    assert re.fullmatch(r"ses_[0-9a-f]{32}", args[1])
    assert len(args) == 2


@pytest.mark.parametrize(
    "user_args",
    [
        ["-s", "x"],
        ["--session=x"],
        ["-c"],
        ["--continue"],
        ["models"],
        ["run", "hi"],
        ["--auto", "models"],
        ["some/dir"],
        ["--version"],
        ["--unknown"],
        ["-p"],
        ["-p", "-c"],
        ["-p", "a", "-p"],
    ],
)
def test_run_args_add_nothing_for_any_other_argument(user_args: list[str]) -> None:
    """Any other argument gives [], since -s ahead of a subcommand fails."""
    assert OpenCodeAgent().get_run_args(user_args) == []


def test_resume_args_name_the_session_once_the_server_has_it(
    mocker: MockerFixture,
) -> None:
    """A 200 from /api/session/<id> gives ["-s", id]."""
    agent = OpenCodeAgent()
    session_id = agent.get_run_args([])[1]
    request = mocker.patch.object(
        LoopbackClient, "request", return_value=(200, {"data": {"id": session_id}})
    )

    resume_args = agent.get_resume_args(_finished_run(_connection("http://host:1")))

    assert resume_args == ["-s", session_id]
    token = base64.b64encode(f"opencode:{SECRET}".encode()).decode()
    request.assert_called_once_with(
        "GET",
        f"http://host:1/api/session/{session_id}",
        headers={"Authorization": f"Basic {token}"},
    )


def test_resume_args_are_none_when_no_message_was_sent(mocker: MockerFixture) -> None:
    """A 404 gives None: the first message is what creates the session."""
    agent = OpenCodeAgent()
    session_id = agent.get_run_args([])[1]
    # The body names the session, so only the status can give None.
    mocker.patch.object(
        LoopbackClient, "request", return_value=(404, {"data": {"id": session_id}})
    )

    run = _finished_run(_connection("http://host:1"))
    assert agent.get_resume_args(run) is None


@pytest.mark.parametrize(
    "user_args",
    [
        ["-s", SESSION_ID],
        ["--session", SESSION_ID],
        [f"--session={SESSION_ID}"],
        ["--auto", "-s", SESSION_ID, "-p", "hi"],
    ],
)
def test_resume_args_repeat_a_session_id_the_user_passed(
    mocker: MockerFixture, user_args: list[str]
) -> None:
    """A session flag naming an ID adds nothing and is hinted again."""
    request = mocker.patch.object(
        LoopbackClient, "request", return_value=(200, {"data": {"id": SESSION_ID}})
    )
    agent = OpenCodeAgent()

    assert agent.get_run_args(user_args) == []
    run = _finished_run(_connection("http://host:1"))
    assert agent.get_resume_args(run) == ["-s", SESSION_ID]
    assert request.call_args.args == (
        "GET",
        f"http://host:1/api/session/{SESSION_ID}",
    )


@pytest.mark.parametrize(
    "user_args",
    [
        ["-c"],
        ["-s"],
        ["-s", ""],
        ["-s", "ses_a/../b"],
        ["-s", "ses_a?x"],
        ["-s", "ses_a\n"],
        ["-s", "other"],
        ["-s", SESSION_ID, "-s", SESSION_ID],
        ["-c", "-s", SESSION_ID],
        ["-s", SESSION_ID, "models"],
    ],
)
def test_resume_args_are_none_when_the_users_session_is_unclear(
    mocker: MockerFixture, user_args: list[str]
) -> None:
    """Arguments not naming one valid ID clear any stored; no request goes."""
    request = mocker.patch.object(LoopbackClient, "request")
    agent = OpenCodeAgent()
    agent.get_run_args([])

    assert agent.get_run_args(user_args) == []
    run = _finished_run(_connection("http://host:1"))
    assert agent.get_resume_args(run) is None
    request.assert_not_called()


def test_resume_args_are_none_when_the_server_lacks_the_users_session(
    mocker: MockerFixture,
) -> None:
    """A 404 for a session ID the user passed gives None."""
    # The body names the session, so only the status can give None.
    mocker.patch.object(
        LoopbackClient, "request", return_value=(404, {"data": {"id": SESSION_ID}})
    )
    agent = OpenCodeAgent()
    agent.get_run_args(["-s", SESSION_ID])

    run = _finished_run(_connection("http://host:1"))
    assert agent.get_resume_args(run) is None


def test_resume_args_are_none_when_the_server_cannot_be_reached(
    mocker: MockerFixture,
) -> None:
    """A PaddockEnvironmentError gives None, not an exception."""
    mocker.patch.object(
        LoopbackClient, "request", side_effect=PaddockEnvironmentError("refused")
    )
    agent = OpenCodeAgent()
    agent.get_run_args([])

    run = _finished_run(_connection("http://host:1"))
    assert agent.get_resume_args(run) is None


@pytest.mark.parametrize(
    "body",
    [None, [], "ses_1", {}, {"data": None}, {"data": []}, {"data": {"id": "ses_1"}}],
)
def test_resume_args_are_none_for_an_unexpected_body(
    mocker: MockerFixture, body: object
) -> None:
    """A 200 not naming this session gives None, as for OpenCode's HTML page."""
    mocker.patch.object(LoopbackClient, "request", return_value=(200, body))
    agent = OpenCodeAgent()
    agent.get_run_args([])

    run = _finished_run(_connection("http://host:1"))
    assert agent.get_resume_args(run) is None


def test_resume_args_are_none_without_a_connection(mocker: MockerFixture) -> None:
    """An unpaired run has no server to ask."""
    request = mocker.patch.object(LoopbackClient, "request")
    agent = OpenCodeAgent()
    agent.get_run_args([])

    assert agent.get_resume_args(_finished_run(None)) is None
    request.assert_not_called()
