from pathlib import Path

import pytest

from paddock.cli import ParsedArgs
from paddock.config.agent_choice import UNNAMED_SERVER
from paddock.config.context import ConfigContext
from paddock.config.sources.base import LoadResult
from paddock.config.sources.user import UserConfigSource


def _ctx(tmp_path: Path, user_path: Path) -> ConfigContext:
    parsed = ParsedArgs(
        agent=None,
        agent_args=[],
        agent_client=None,
        agent_server=None,
        build_args={},
        build_context=None,
        build_dockerfile=None,
        build_policy=None,
        command=[],
        dry_run=False,
        image=None,
        network=None,
        paddock_args=[],
        quiet=False,
        volumes={},
        workdir=None,
    )
    return ConfigContext(
        parsed=parsed,
        environ={},
        workdir=tmp_path,
        user_config_path=user_path,
    )


def test_source_key() -> None:
    """SOURCE_KEY is 'user'."""
    assert UserConfigSource.SOURCE_KEY == "user"


def test_weight() -> None:
    """WEIGHT is 20."""
    assert UserConfigSource.WEIGHT == 20


def test_load_missing_returns_empty_runner(tmp_path: Path) -> None:
    """Missing config file yields a valid empty instance and empty meta."""
    ctx = _ctx(tmp_path, tmp_path / "nope.toml")
    result = UserConfigSource().load(ctx)
    assert result.instance.is_valid()
    assert result.instance.cleaned_data == {}
    assert result.meta == {}


def test_load_strips_projects_and_config(tmp_path: Path) -> None:
    """projects and config sections are stripped from instance; only standard keys remain."""
    cfg = tmp_path / "user.toml"
    cfg.write_text(
        'image = "u:1.0"\nagent = "claude"\n'
        '[projects."/abs"]\nimage = "p:2"\n'
        "[config.allowlist]\nproject_toml = true\n"
    )
    result = UserConfigSource().load(_ctx(tmp_path, cfg))
    assert result.instance.is_valid()
    assert result.instance.cleaned_data == {
        "image": "u:1.0",
        "agent": {"client": "claude", "server": UNNAMED_SERVER},
    }


def test_load_invalid_toml(tmp_path: Path) -> None:
    """Invalid TOML yields a non-valid instance."""
    cfg = tmp_path / "user.toml"
    cfg.write_text("not = valid = toml")
    result = UserConfigSource().load(_ctx(tmp_path, cfg))
    assert not result.instance.is_valid()


def test_load_returns_loadresult_with_meta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """User source surfaces [config] as validated meta, not stripped silently."""
    cfg = tmp_path / "config.toml"
    cfg.write_text('image = "u:1"\n[config.allowlist]\nproject_toml = true\n')
    from paddock.cli import parse_args
    from paddock.config.context import ConfigContext

    ctx = ConfigContext(
        parsed=parse_args([]),
        environ={},
        workdir=tmp_path,
        user_config_path=cfg,
    )
    result = UserConfigSource().load(ctx)
    assert isinstance(result, LoadResult)
    assert result.instance.cleaned_data == {"image": "u:1"}
    # Unset allowlist keys arrive as None from the mapper; only the explicit
    # key matters here.
    assert result.meta["allowlist"]["project_toml"] is True
