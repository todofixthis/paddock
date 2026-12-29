from pathlib import Path
from typing import Any

import filters as f
from filters_pydantic import FilterField
from pydantic import BaseModel, ConfigDict, Field

from paddock.config.agent_choice import UNNAMED_SERVER
from paddock.config.filters import AgentHalf, Volume, VolumeSpec

BUILD_POLICIES = ("always", "daily", "if-missing", "weekly")
CONTAINER_HOME = "/root"

# Every model here forbids extra keys: by default pydantic drops an unknown key
# in silence, where a FilterMapper with allow_extra_keys=False reports it
# (ADR 031).
#
# A chain given to FilterField is a filter class, a macro, or a lambda that
# builds every filter: an instance also held by a FilterMapper, a
# FilterRepeater or another chain files its errors under the wrong key
# (ADR 031). No chain here looks up a host path, which would resolve against
# the process cwd (ADR 012).


class AgentHalves(BaseModel):
    """The merged ``agent`` table: the client and server a run chooses (ADR 018).

    The loader replaces an unnamed ``server`` with the client's default, or
    ``False``, after validation.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    client: str | bool = FilterField(AgentHalf, default="claude")
    server: str | bool = FilterField(AgentHalf, default=UNNAMED_SERVER)


class AgentSettings(BaseModel):
    """One merged ``agents.<name>`` entry (ADR 017).

    ``model_fields_set`` tells a setting the config gave from a default.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # f.Type(str) goes ahead of f.Unicode, which alone would coerce 1 to "1".
    extra_args: list[str] = FilterField(
        lambda: f.Array | f.FilterRepeater(f.Type(str) | f.Unicode),
        default_factory=list,
    )
    # A dict, not a model: ServerSettings.from_config reads the chosen
    # server's table and checks it on disk, after the merged pass (ADR 019).
    server: dict[str, Any] = Field(default_factory=dict)


class BuildConfig(BaseModel):
    """A ``build`` table with its defaults applied (ADR 031).

    Without a ``dockerfile``, ``policy`` pulls the image instead of building
    it (ADR 013). ``context`` and ``dockerfile`` are absolute: whichever code
    builds this has already resolved them.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    args: dict[str, str] = FilterField(
        lambda: f.Type(dict) | f.FilterRepeater(f.Unicode), default_factory=dict
    )
    context: Path | None = None
    dockerfile: Path | None = None
    policy: str = FilterField(lambda: f.Choice(BUILD_POLICIES), default="if-missing")


class Config(BaseModel):
    """The merged config that the loader hands to the rest of paddock (ADR 031).

    Its fields are the keys of ``CONFIG_FIELDS``. Each source has already
    validated its own values, made host paths absolute and looked them up, so
    this model checks the merged whole and applies defaults.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: AgentHalves = Field(default_factory=AgentHalves)
    agents: dict[str, AgentSettings] = Field(default_factory=dict)
    build: BuildConfig | None = None
    image: str = FilterField(lambda: f.NotEmpty(allow_none=False) | f.Unicode)
    network: str | None = FilterField(f.Unicode, default=None)
    # Host paths (the keys) are kept as given: FilterRepeater filters only the
    # values.
    volumes: dict[str, VolumeSpec] = FilterField(
        lambda: f.Type(dict) | f.FilterRepeater(Volume(home_dir=CONTAINER_HOME)),
        default_factory=dict,
    )
