import pytest

from paddock import __version__
from paddock.cli import parse_args


def test_no_args() -> None:
    """Invoking paddock with no arguments yields all-None paddock flags and an empty command."""
    result = parse_args([])
    assert result.image is None
    assert result.agent is None
    assert result.command == []
    assert result.agent_args == []
    assert result.volumes == {}
    assert not result.dry_run
    assert not result.quiet


def test_image_flag() -> None:
    """--image sets the container image; no positional means empty command."""
    result = parse_args(["--image=ubuntu:22.04"])
    assert result.image == "ubuntu:22.04"
    assert result.command == []


def test_agent_flag() -> None:
    """--agent sets the agent name."""
    result = parse_args(["--agent=claude"])
    assert result.agent == "claude"


def test_positional_becomes_command() -> None:
    """
    A bare positional argument and everything after it replaces the agent's command.
    'claude' is interpreted as a program name, not the paddock --agent flag.
    '--agent=plan' is a flag passed to the claude program, not to paddock.
    """
    result = parse_args(["claude", "--agent=plan"])
    assert result.command == ["claude", "--agent=plan"]
    assert result.agent_args == []
    assert result.agent is None


def test_paddock_flags_before_positional() -> None:
    """Paddock flags before the positional are parsed; the positional starts the command."""
    result = parse_args(["--agent=claude", "/bin/bash"])
    assert result.agent == "claude"
    assert result.command == ["/bin/bash"]
    assert result.agent_args == []


def test_quoted_positional_is_a_single_command_token() -> None:
    """A quoted prompt before '--' is a command to execute, not a prompt."""
    result = parse_args(["--agent=claude", "fix this bug"])
    assert result.command == ["fix this bug"]
    assert result.agent_args == []


def test_double_dash_passes_args_to_agent_command() -> None:
    """Everything after '--' is appended to the agent's command, not replacing it."""
    result = parse_args(["--agent=claude", "--", "--resume"])
    assert result.agent == "claude"
    assert result.command == []
    assert result.agent_args == ["--resume"]


def test_double_dash_program_name_is_an_argument() -> None:
    """A program name after '--' is an argument to the agent's command."""
    result = parse_args(["--agent=claude", "--", "/bin/bash"])
    assert result.command == []
    assert result.agent_args == ["/bin/bash"]


def test_double_dash_with_nothing_after() -> None:
    """A trailing '--' with nothing after it runs the agent's command unchanged."""
    result = parse_args(["--agent=claude", "--"])
    assert result.command == []
    assert result.agent_args == []


def test_double_dash_multiple_occurrences() -> None:
    """
    Multiple '--' occurrences: only the first is treated as a paddock/args split.
    Subsequent '--' are passed through to the agent's command unchanged.
    """
    result = parse_args(["--agent=opencode", "--", "--continue", "--", "auth", "login"])
    assert result.agent == "opencode"
    assert result.command == []
    assert result.agent_args == ["--continue", "--", "auth", "login"]


def test_double_dash_after_positional() -> None:
    """
    '--' after a positional arg: the positional already ended paddock parsing,
    so '--' passes through to the replacement command verbatim.
    """
    result = parse_args(["--agent=opencode", "web", "--", "--port=4096"])
    assert result.agent == "opencode"
    assert result.command == ["web", "--", "--port=4096"]
    assert result.agent_args == []


def test_unknown_flag_is_error() -> None:
    """An unrecognised flag before any positional or '--' exits non-zero."""
    with pytest.raises(SystemExit):
        parse_args(["--not-a-paddock-flag"])


def test_agent_flag_before_double_dash_is_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An agent's own flag before '--' is not a paddock flag, so it is an error."""
    with pytest.raises(SystemExit) as exc:
        parse_args(["--agent=claude", "--resume"])
    assert exc.value.code != 0
    assert "--resume" in capsys.readouterr().err


def test_volume_flag() -> None:
    """--volume=/host:/container:rw mounts a volume with read-write access."""
    result = parse_args(["--volume=/host:/container:rw"])
    assert result.volumes == {"/host": "/container:rw"}


def test_volume_flag_repeated() -> None:
    """Multiple --volume flags accumulate into a dict keyed by host path."""
    result = parse_args(["--volume=/a:/ca", "--volume=/b:/cb:ro"])
    assert result.volumes == {"/a": "/ca", "/b": "/cb:ro"}


def test_volume_flag_no_mode() -> None:
    """--volume without a mode suffix stores the container path as-is (no ':ro' appended here)."""
    # Note: ':ro' is appended by the Volume filter during config schema validation,
    # not by the CLI parser. The CLI uses a different format than config.toml:
    # CLI: /host:/container[:mode]   (colon-separated host and container spec)
    # TOML: host_path = "container_path[:mode]"  (two separate fields)
    # _parse_volume() is intentionally NOT using the Volume filter for this reason.
    result = parse_args(["--volume=/host:/container"])
    assert result.volumes == {"/host": "/container"}


def test_dry_run_flag() -> None:
    """--dry-run prints the docker command and exits without running it."""
    result = parse_args(["--dry-run"])
    assert result.dry_run


def test_quiet_flag() -> None:
    """--quiet suppresses all log output."""
    result = parse_args(["--quiet"])
    assert result.quiet


def test_workdir_flag() -> None:
    """--workdir overrides the directory used to locate project config and as the cwd mount."""
    result = parse_args(["--workdir=/tmp/myproject"])
    assert result.workdir == "/tmp/myproject"


def test_help_documents_build_args_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """--help documents --build-args-KEY=VALUE, which argparse never sees."""
    with pytest.raises(SystemExit) as exc:
        parse_args(["--help"])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert "--build-args-KEY=VALUE" in captured.out


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """--version prints the package version and exits 0."""
    with pytest.raises(SystemExit) as exc:
        parse_args(["--version"])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert captured.out == f"paddock {__version__}\n"


def test_version_after_positional_passes_to_command() -> None:
    """--version after a positional belongs to the container command."""
    result = parse_args(["claude", "--version"])
    assert result.command == ["claude", "--version"]


def test_build_flags() -> None:
    """Build config can be overridden via CLI flags."""
    result = parse_args(
        ["--build-dockerfile=/Dockerfile", "--build-context=.", "--build-policy=always"]
    )
    assert result.build_dockerfile == "/Dockerfile"
    assert result.build_context == "."
    assert result.build_policy == "always"


def test_abbreviated_flag_is_error(capsys: pytest.CaptureFixture[str]) -> None:
    """An abbreviation of a paddock flag is not a paddock flag, so it is an error."""
    with pytest.raises(SystemExit) as exc:
        parse_args(["--dry"])
    assert exc.value.code != 0
    assert "--dry" in capsys.readouterr().err


def test_agent_half_flags_populate_parsed_args() -> None:
    """--agent-client and --agent-server each set one half; both default off."""
    result = parse_args(["--agent-client=x", "--agent-server=y"])
    assert result.agent_client == "x"
    assert result.agent_server == "y"
    assert parse_args([]).agent_client is None
    assert parse_args([]).agent_server is None


def test_agent_half_flags_accept_the_space_form() -> None:
    """A space-separated value belongs to the flag, not to a command."""
    result = parse_args(["--agent-client", "x", "--agent-server", "y"])
    assert result.agent_client == "x"
    assert result.agent_server == "y"
    assert result.command == []


def test_agent_server_false_is_kept_as_written() -> None:
    """The config source, not the parser, maps "false" to no server."""
    assert parse_args(["--agent-server=false"]).agent_server == "false"


def test_paddock_args_keep_build_args_and_stop_at_the_separator() -> None:
    """paddock_args holds every token before '--', --build-args-* included, so a hint can repeat them."""
    parsed = parse_args(["--build-args-X=y", "--image", "i", "--", "-p"])
    assert parsed.paddock_args == ["--build-args-X=y", "--image", "i"]
