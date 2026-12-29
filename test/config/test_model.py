"""The merged config's pydantic model (ADR 031)."""

from typing import Any

import filters as f
import pytest
from filters_pydantic import PydanticModel
from pydantic import ValidationError

from paddock.config.agent_choice import UNNAMED_SERVER
from paddock.config.filters import VolumeSpec
from paddock.config.model import AgentHalves, Config


def _run(data: dict[str, Any]) -> f.FilterRunner:
    """Validate a merged config dict as the loader's final pass does."""
    return f.FilterRunner(PydanticModel(Config), data)


def _config(data: dict[str, Any]) -> Config:
    """Return the model for a merged config dict that must be valid."""
    runner = _run(data)
    assert runner.is_valid(), runner.errors
    config = runner.cleaned_data
    assert isinstance(config, Config)
    return config


def test_config_applies_defaults() -> None:
    """A config holding only an image takes every other field's default."""
    config = _config({"image": "img"})
    assert config.agent == AgentHalves(client="claude", server=UNNAMED_SERVER)
    assert config.agents == {}
    assert config.build is None
    assert config.network is None
    assert config.volumes == {}


def test_build_config_applies_defaults() -> None:
    """An empty build table means a pull under the if-missing policy."""
    build = _config({"image": "img", "build": {}}).build
    assert build is not None
    assert build.args == {}
    assert build.context is None
    assert build.dockerfile is None
    assert build.policy == "if-missing"


def test_config_is_frozen() -> None:
    """A reader cannot assign to a field of the merged config."""
    config = _config({"image": "img"})
    with pytest.raises(ValidationError):
        config.image = "other"


def test_config_rejects_unknown_key() -> None:
    """An unknown top-level key is an error, not silently dropped."""
    assert "bogus" in _run({"image": "img", "bogus": 1}).errors


def test_config_requires_image() -> None:
    """A merged config that no source gave an image is rejected."""
    assert _run({}).errors["image"][0]["message"] == "Field required"


def test_config_rejects_empty_image() -> None:
    """An empty image string is rejected, as it was before the model."""
    assert "image" in _run({"image": ""}).errors


def test_build_config_rejects_unknown_policy() -> None:
    """A policy outside BUILD_POLICIES reports under its dotted key."""
    errors = _run({"image": "img", "build": {"policy": "nope"}}).errors
    assert "build.policy" in errors


def test_build_config_rejects_args_array() -> None:
    """Build args given as an array are an error, not a crash at the build."""
    errors = _run({"image": "img", "build": {"args": ["A=1"]}}).errors
    assert "build.args" in errors


def test_config_keeps_cleaned_volumes() -> None:
    """Volume specs a source already cleaned pass through unchanged."""
    volumes = {"/a": VolumeSpec("/x", "ro"), "/b": VolumeSpec("/y", "rw")}
    assert _config({"image": "img", "volumes": volumes}).volumes == volumes


def test_config_cleans_raw_volume_spec() -> None:
    """A raw container path spec is expanded against the container's home."""
    config = _config({"image": "img", "volumes": {"/a": "~/x"}})
    assert config.volumes == {"/a": VolumeSpec("/root/x", "ro")}


def test_config_keeps_volume_host_paths_as_given() -> None:
    """The model looks up no host path, so a missing one is not an error."""
    config = _config({"image": "img", "volumes": {"/no/such/dir": "/x"}})
    assert list(config.volumes) == ["/no/such/dir"]


def test_agent_halves_accepts_false_and_unnamed() -> None:
    """The shell client and an unnamed server are both valid halves."""
    agent = _config(
        {"image": "img", "agent": {"client": False, "server": UNNAMED_SERVER}}
    ).agent
    assert agent.client is False
    assert agent.server == UNNAMED_SERVER


def test_agent_halves_rejects_true() -> None:
    """Boolean True names no client."""
    errors = _run({"image": "img", "agent": {"client": True}}).errors
    assert "agent.client" in errors


def test_agent_settings_records_which_fields_were_set() -> None:
    """An entry setting only server leaves extra_args defaulted and unset."""
    agents = _config(
        {"image": "img", "agents": {"x": {"server": {"image": "s"}}}}
    ).agents
    assert agents["x"].model_fields_set == {"server"}
    assert agents["x"].extra_args == []


def test_agent_settings_rejects_non_string_extra_arg() -> None:
    """A number in extra_args is rejected rather than turned into a string."""
    errors = _run({"image": "img", "agents": {"x": {"extra_args": [1]}}}).errors
    assert any(key.startswith("agents.x.extra_args") for key in errors)
