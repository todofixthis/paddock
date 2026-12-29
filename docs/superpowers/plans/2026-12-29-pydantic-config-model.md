# Pydantic Config Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The loader's merged pass validates into a frozen pydantic model built with `phx-filters-pydantic`, and every reader of the merged config uses its attributes.

**Architecture:** `src/paddock/config/model.py` holds `Config` and its nested models. `ConfigLoader.resolve` runs `PydanticModel(Config)` in a `FilterRunner` in place of `standard_config_schema(merged=True)`. Per-source schemas, the allowlist and the merge stay as they are. Completed pre-work: the design doc and ADR 031 are committed on the branch.

**Tech Stack:** Python 3.12+, `phx-filters` 4.0.0b1, `phx-filters-pydantic` 1.0.0b1, pydantic 2, pytest, mypy strict.

**Spec:** `docs/superpowers/specs/2026-12-29-pydantic-config-model-design.md`

**Worktree:** `/home/user/paddock` (branch: `claude/youthful-bardeen-esij2p`). The session's checkout is already isolated on its own branch, so there is no separate worktree.

## Global Constraints

- Every config file, environment variable and flag that is valid today stays valid and means the same thing. Only the merged pass's error text changes.
- Per-source schemas, `Allowlist` and `ConfigLoader._merge`/`_deep_merge` are not modelled.
- No change to `/home/user/filters` or `/home/user/filters-pydantic`. Anything in either library that gets in the way goes in **Findings** at the foot of this plan, with a minimal reproduction, and is not worked around silently.
- Dependency bound: `phx-filters-pydantic>=1.0.0b1,<2`; `exclude-newer-package` gains `phx-filters-pydantic = false`.
- Each model sets `model_config = ConfigDict(extra="forbid", frozen=True)`.
- A chain passed to `FilterField` is a filter class, a `filter_macro`, or a zero-argument lambda that builds every filter. Never a module-level chain instance.
- Project rules: tests are flat functions with a one-line docstring; no lambda in `parametrize`; comments on the line above; Google docstrings on non-trivial functions; NZ English.
- Commit with `uv run git commit`. Run all `uv run` commands from `/home/user/paddock`.
- The test count from `uv run pytest --collect-only -q` (1014 before this work) does not fall.

## Review Focus

1. `build.args` given as a TOML array. Each source accepts it today and the run then crashes at `**args`. Expect a `[final:build.args]` config error instead. Test in Task 2.
2. An `agents.<name>` entry that sets only `server`. Expect no "No agent named" warning, since `extra_args` was not given. Test in Task 3.
3. `volumes` merged from two sources, whose values are already `VolumeSpec`. Expect both to survive the model unchanged. Test in Task 2.
4. No source sets `image`. Expect exit 1 with `[final:image] Field required` on stderr. Test in Task 3.
5. `agent.server` left unnamed with a client that has a default server. Expect `config.agent.server` to hold the resolved name on the frozen model. Test in Task 3.
6. A chosen server's `agents.<name>.server.build.args` given as a TOML array. `_server_settings_schema` accepts it. Expect a `ConfigError` for `[agents.<name>.server.build.args]`, not a traceback, on a dry run too. Test in Task 3.

---

## File Map

- Create: `src/paddock/config/model.py`, `test/config/test_model.py`
- Modify: `pyproject.toml`, `uv.lock`, `src/paddock/config/loader.py`, `src/paddock/config/schema.py`, `src/paddock/config/server_settings.py`, `src/paddock/config/sources/` (`base.py`, `cli.py`, `env.py`, `project_overrides.py`, `project_toml.py`, `user.py`), `src/paddock/__main__.py`, `src/paddock/docker/builder.py`, `src/paddock/docker/factory.py`, `src/paddock/docker/server.py`
- Modify (tests): `test/config/test_loader.py`, `test/config/test_schema.py`, `test/config/test_fields.py`, `test/config/test_server_settings.py`, `test/docker/test_builder.py`, `test/docker/test_factory.py`, `test/docker/test_server.py`, `test/test_main.py`
- Modify (docs): `docs/usage/configuration.rst`, `docs/upgrading_to_v2.rst`, `.agents/rules/project.md`
- Delete at the end: the spec and this plan

### Task 1: Add the dependency

**Files:** `pyproject.toml`, `uv.lock`

- [ ] **Step 1:** Run `uv run pytest --collect-only -q | tail -1` and note the count.
- [ ] **Step 2:** In `pyproject.toml`, add `"phx-filters-pydantic>=1.0.0b1,<2",` to `[project]` dependencies after `phx-filters`, and `phx-filters-pydantic = false` to `[tool.uv]`'s `exclude-newer-package`, keeping it alphabetical.
- [ ] **Step 3:** Run `uv sync --group=dev`. Expected: exit 0, `phx-filters-pydantic` and `pydantic` installed.
- [ ] **Step 4:** Run `uv run python -c "import filters as f; from filters_pydantic import FilterField; print(f.ext.PydanticModel)"`. Expected: prints the class.
- [ ] **Step 5: Commit.** Run `git status` to catch any related unstaged or untracked files (e.g. lock files after dependency changes), then use the `creative-commits` skill.

### Task 2: The model

**Files:**
- Create: `src/paddock/config/model.py`
- Test: `test/config/test_model.py`

**Interfaces:**
- Consumes: `AgentHalf`, `Volume`, `VolumeSpec` from `paddock.config.filters`; `UNNAMED_SERVER` from `paddock.config.agent_choice`; `BUILD_POLICIES`, `CONTAINER_HOME` (move both from `schema.py` into `model.py` and import them back into `schema.py`, so `model.py` does not import `schema.py`).
- Produces:

```python
class AgentHalves(BaseModel):
    client: str | bool  # chain AgentHalf, default "claude"
    server: str | bool  # chain AgentHalf, default UNNAMED_SERVER

class AgentSettings(BaseModel):
    extra_args: list[str]  # chain f.Array | f.FilterRepeater(f.Type(str) | f.Unicode), default []
    server: dict[str, Any]  # type hint only, default {}

class BuildConfig(BaseModel):
    args: dict[str, str]  # chain f.Type(dict) | f.FilterRepeater(f.Unicode), default {}
    context: Path | None  # type hint only, default None
    dockerfile: Path | None  # type hint only, default None
    policy: str  # chain f.Choice(BUILD_POLICIES), default "if-missing"

class Config(BaseModel):
    agent: AgentHalves  # default AgentHalves()
    agents: dict[str, AgentSettings]  # default {}
    build: BuildConfig | None  # default None
    image: str  # chain f.NotEmpty(allow_none=False) | f.Unicode, required
    network: str | None  # chain f.Unicode, default None
    volumes: dict[str, VolumeSpec]  # chain f.Type(dict) | f.FilterRepeater(Volume(home_dir=CONTAINER_HOME)), default {}
```

The existing `AgentChoice` class in `agent_choice.py` keeps its name; the model is `AgentHalves`.

The comments above name each chain's filters. In the code, `AgentHalf` and `f.Unicode` pass to `FilterField` as classes, and every composed chain is wrapped in `lambda:`, as Global Constraints requires.

- [ ] **Step 1: Write the failing tests** in `test/config/test_model.py`. A module-level helper `_run(data: dict[str, Any]) -> f.FilterRunner` returns `f.FilterRunner(PydanticModel(Config), data)`. The listing below is abbreviated: write each test with `-> None` and a one-line docstring, as mypy strict and the project rules require. Tests, each a flat function:

```python
def test_config_applies_defaults():
    config = _run({"image": "img"}).cleaned_data
    assert config.agent == AgentHalves(client="claude", server=UNNAMED_SERVER)
    assert (config.agents, config.build, config.network, config.volumes) == ({}, None, None, {})

def test_build_config_applies_defaults():
    build = _run({"image": "img", "build": {}}).cleaned_data.build
    assert (build.args, build.context, build.dockerfile, build.policy) == ({}, None, None, "if-missing")

def test_config_is_frozen():
    config = _run({"image": "img"}).cleaned_data
    with pytest.raises(ValidationError):
        config.image = "other"

def test_config_rejects_unknown_key():
    assert "bogus" in _run({"image": "img", "bogus": 1}).errors

def test_config_requires_image():
    assert _run({}).errors["image"][0]["message"] == "Field required"

def test_config_rejects_empty_image():
    assert "image" in _run({"image": ""}).errors

def test_build_config_rejects_unknown_policy():
    assert "build.policy" in _run({"image": "img", "build": {"policy": "nope"}}).errors

def test_build_config_rejects_args_array():
    assert "build.args" in _run({"image": "img", "build": {"args": ["A=1"]}}).errors

def test_config_keeps_cleaned_volumes():
    volumes = {"/a": VolumeSpec("/x", "ro"), "/b": VolumeSpec("/y", "rw")}
    assert _run({"image": "img", "volumes": volumes}).cleaned_data.volumes == volumes

def test_config_cleans_raw_volume_spec():
    assert _run({"image": "img", "volumes": {"/a": "~/x"}}).cleaned_data.volumes == {"/a": VolumeSpec("/root/x", "ro")}

def test_agent_halves_accepts_false_and_unnamed():
    agent = _run({"image": "img", "agent": {"client": False, "server": UNNAMED_SERVER}}).cleaned_data.agent
    assert (agent.client, agent.server) == (False, UNNAMED_SERVER)

def test_agent_halves_rejects_true():
    assert "agent.client" in _run({"image": "img", "agent": {"client": True}}).errors

def test_agent_settings_records_which_fields_were_set():
    agents = _run({"image": "img", "agents": {"x": {"server": {"image": "s"}}}}).cleaned_data.agents
    assert agents["x"].model_fields_set == {"server"}
    assert agents["x"].extra_args == []

def test_agent_settings_rejects_non_string_extra_arg():
    assert any(key.startswith("agents.x.extra_args") for key in _run({"image": "img", "agents": {"x": {"extra_args": [1]}}}).errors)
```

- [ ] **Step 2:** Run `uv run pytest test/config/test_model.py -q`. Expected: collection error, `No module named 'paddock.config.model'`.
- [ ] **Step 3: Implement `model.py`** to the Interfaces block. Each model has a docstring citing ADR 031; `AgentSettings.server` carries a comment that `ServerSettings.from_config` reads it as a dict (ADR 019). If mypy rejects a `FilterField` default-slot assignment, first try annotating the chain's type; if the library's types make that impossible, record it under Findings before adding an ignore.
- [ ] **Step 4:** Run `uv run pytest test/config/test_model.py -q && uv run mypy src test && uv run ruff check`. Expected: all pass.
- [ ] **Step 5: Commit.** Run `git status` to catch any related unstaged or untracked files (e.g. lock files after dependency changes), then use the `creative-commits` skill.

### Task 3: Switch the loader and the readers

One task, because `ResolvedConfig.config`'s type changes for every reader at once.

**Files:** every `src` and test file in the File Map except `model.py`, `test_model.py` and the docs.

**Interfaces:**
- Consumes: Task 2's models.
- Produces:
  - `ResolvedConfig.config: Config`
  - `standard_config_schema(*, base_dir, check_paths=True, extra_keys=None, server_settings=False)`, with no `merged` parameter and per-source behaviour only
  - `ImageSourceFactory.from_config(build_config: BuildConfig, *, agent_build_args, environ) -> ImageSource`
  - `ServerSettings.build: BuildConfig | None`
  - `DockerCommandBuilder.__init__(*, config: Config, ...)`

- [ ] **Step 1: Write the failing loader tests** in `test/config/test_loader.py`, following that file's existing fixtures for building a loader and its sources:
  - `test_resolve_returns_a_config_model`: `isinstance(resolved.config, Config)`.
  - `test_resolve_reports_a_missing_image_as_field_required`: the raised `ExceptionGroup` holds a `ConfigError` whose text is `[final:image] Field required`.
  - `test_resolve_stores_the_default_server_on_the_model`: with a client whose `DEFAULT_SERVER` is set and no server named, `resolved.config.agent.server` equals that default and `resolved.server_key` matches.
  - `test_resolve_does_not_warn_for_server_only_agent_settings`: an `agents.<unknown>` entry holding only `server` logs the "No server named" warning and not the "No agent named" one. This one is a regression guard: it passes before and after.
  - In `test/config/test_server_settings.py`, `test_from_config_reports_a_build_args_array`: `ServerSettings.from_config({"image": "s", "build": {"args": ["A=1"]}}, key="x", default_image=None)` raises an `ExceptionGroup` holding a `ConfigError` whose text starts `[agents.x.server.build.args]`.
- [ ] **Step 2:** Run them. Expected: the first three fail (`config` is a dict; the message is `Non-empty value expected.`; `agent` is a dict), the regression guard passes, and the `ServerSettings` test fails because no error is raised.
- [ ] **Step 3: Loader.** In `ConfigLoader.resolve`, validate with `f.FilterRunner(PydanticModel(Config), merged)`. Delete `_apply_defaults`; `_merge` returns the merged dict. `_resolve_server(agent: AgentHalves, agent_key: str) -> tuple[AgentHalves, str | None]` returns `agent.model_copy(update={"server": server})`, and `resolve` stores it with `config.model_copy(update={"agent": agent})`. `_extra_args`, `_server_settings` and `_warn_unknown_agent_settings` read attributes; the warning tests `"extra_args" in settings.model_fields_set` and `"server" in settings.model_fields_set`.
- [ ] **Step 4: Schema.** Remove `merged` from `_standard_fields` and `standard_config_schema` (keep the `merged=False` branches), drop `merged=False` at every call site, and delete `ConfigSchema`. Update the docstrings that describe two modes.
- [ ] **Step 5: Readers.** `__main__.py`, `docker/builder.py`: attribute access; `config.get("build")` becomes `config.build is not None`, `config.get("network")` becomes `config.network`. `docker/factory.py` reads `build_config.policy`, `.dockerfile`, `.context`, `.args`. `ServerSettings._build` returns a `BuildConfig | None`. It resolves the paths as it does today, then validates `{"args": ..., "context": ..., "dockerfile": ..., "policy": ...}` (omitting keys the table does not set, and any path that failed `_host_path`) with `f.FilterRunner(PydanticModel(BuildConfig), table)`, and appends one `ConfigError(f"[{label}.{key}] {message}")` to `errors` for each error, as `_host_path` does. It never lets a `pydantic.ValidationError` escape: `__main__` catches only `ConfigError`. `docker/server.py` types `build` as `BuildConfig`.
- [ ] **Step 6: Migrate the tests.**
  - `test_schema.py`: each case that runs through `ConfigSchema` or `merged=True` moves to `test_model.py` and runs through `_run`, keeping its assertion where the behaviour still holds and asserting the new error key or text where it changed. A case that asserted the merged pass looks up a host path is rewritten to assert the model keeps the path as given. No case is deleted without a replacement.
  - `test_fields.py` or `test_schema.py`'s co-location test: add `test_config_model_fields_match_config_fields`, asserting `set(Config.model_fields) == set(CONFIG_FIELDS)` and `set(BuildConfig.model_fields) == set(CONFIG_FIELDS["build"])`.
  - `test_loader.py`, `test_main.py`: `config[...]` becomes attribute access.
  - `test_builder.py`, `test_factory.py`, `test_server.py`, `test_server_settings.py`: build `Config(...)` and `BuildConfig(...)` where they built dicts. A shared helper may live in the test module that uses it.
- [ ] **Step 7:** Run `uv run pytest -q && uv run mypy src test && uv run ruff check && uv run black --check . && uv run pytest --collect-only -q | tail -1`. Expected: all pass; the count is at least Task 1's.
- [ ] **Step 8:** Run `rg -n 'merged=|ConfigSchema|_apply_defaults' src test; rg -n 'config\[\"|config\.get\(' src/paddock/__main__.py src/paddock/docker src/paddock/config/loader.py test/docker/test_builder.py test/docker/test_factory.py`. Expected: no hit from either command.
- [ ] **Step 9: Commit.** Run `git status` to catch any related unstaged or untracked files (e.g. lock files after dependency changes), then use the `creative-commits` skill.

### Task 4: Docs and agent rules

**Files:** `docs/usage/configuration.rst`, `docs/upgrading_to_v2.rst`, `.agents/rules/project.md`

- [ ] **Step 1:** In a new temporary directory with `HOME` and `XDG_CONFIG_HOME` pointed at it (uv writes a `.cache` there, which is harmless) and every `PADDOCK_*` variable unset, run `uv run --project /home/user/paddock paddock --dry-run; echo "exit=$?"`. Expected: `[final:image] Field required` on stderr and `exit=1`. Use the printed text verbatim in the next step.
- [ ] **Step 2:** Replace each quotation of `[final:image] Non-empty value expected.` in the two docs with the printed text: three in `docs/usage/configuration.rst` and one in `docs/upgrading_to_v2.rst` as of this writing. Leave `[project_toml:image] Non-empty value expected.` in `docs/usage/project-config.rst` alone. Then run `rg -n 'final:image\] Non-empty' docs README.rst -g '!docs/superpowers/**'`. Expected: no hit.
- [ ] **Step 3:** In `.agents/rules/project.md`'s Architecture section, add one sentence: the merged config is the pydantic model in `config/model.py` (ADR 031), so a new config key needs a field there, an entry in the per-source schema and an entry in `CONFIG_FIELDS`.
- [ ] **Step 4:** Run `uv run make -C docs clean && uv run make -C docs html SPHINXOPTS=-W`. Expected: exit 0.
- [ ] **Step 5:** Run the audience-surrogate review on `.agents/rules/project.md` and the `phx:nz-english` scan on the changed files.
- [ ] **Step 6: Commit.** Run `git status` to catch any related unstaged or untracked files (e.g. lock files after dependency changes), then use the `creative-commits` skill.

### Task 5: End-to-end check and hand-over

- [ ] **Step 1:** Run `uv run tox -p`. Expected: every environment passes.
- [ ] **Step 2:** Use the `e2e-testing` skill to run real `paddock` against Docker. Cover at least: a run with a user config that sets `image`, `volumes` and `build`; a run with `agent = false`; and the missing-`image` error.
- [ ] **Step 3:** Complete **Findings** below.
- [ ] **Step 4:** Delete `docs/superpowers/specs/2026-12-29-pydantic-config-model-design.md` and this plan, moving Findings into the pull-request description first.
- [ ] **Step 5: Commit.** Run `git status` to catch any related unstaged or untracked files (e.g. lock files after dependency changes), then use the `creative-commits` skill. Then open the pull request against `develop`.

## Findings

Known before implementation:

1. **`FilterField` takes no per-run argument.** A chain is fixed at class definition or built by a zero-argument callable, so a model cannot anchor a path to a base directory chosen at run time.
2. **A chain's errors do not survive `FilterField` then `PydanticModel` unchanged.** Codes are dropped, sub-keys fold into one message, and pydantic adds `Value error, `. Two bad volumes report as one line, `[final:volumes] Value error, /a.mode: ...; /b: ...`.
3. **A missing key reports pydantic's `Field required`, not the chain's message**, because pydantic rejects it before the chain runs.

*(Add each new finding here as it is met, with a minimal reproduction.)*

## Intentional Decisions

*(Populated during review — reviewers must not re-raise these)*

## Self-Review Checklist

- [ ] Does the plan header include a `**Worktree:**` field naming the existing worktree and branch?
- [ ] Does every commit step remind the agent to run `git status` first?
- [ ] Does the plan include an Intentional Decisions section?
- [ ] Does the final task delete the plan file?
- [ ] Does every spec section map to a task?
