# Validate the merged config as a pydantic model

Paddock adopts `phx-filters-pydantic` for the config that the loader hands to the rest
of the program. The work is the last end-to-end test of Filters v4 and Pydantic Filters
v1 before both go to general availability, so it has two outputs: the change to paddock,
and a list of everything in the two libraries that got in the way.

Delete this file on the branch that finishes the work. By then the ADR holds the
decision.

## Goals, non-goals and anti-goals

Goals:

- `ResolvedConfig.config` is a typed, frozen pydantic model, so a type checker reports a
  misspelt key in `__main__.py` or `docker/`.
- Paddock uses both directions of the library where they fit: `FilterField` runs a filter
  chain in a model field, and `PydanticModel` runs the model inside a `FilterRunner`.
- A findings list records each defect, gap or awkward spot met in `phx-filters` 4.0.0b1
  and `phx-filters-pydantic` 1.0.0b1, with a minimal reproduction where one exists.
- An ADR records the decision and where the model stops.

Non-goals:

- Changing what config paddock accepts. Every config file, environment variable and
  flag that is valid today stays valid, and means the same thing.
- Moving the per-source schemas, the allowlist or the merge to models.
- Fixing the two libraries. A finding is reported, not patched, unless the maintainer
  asks.

Anti-goals, which would make the work a failure even if it ran:

- A model forced onto a schema that it does not fit, kept only to exercise the library.
- A finding smoothed over in paddock and left off the list.

## Approaches

Three ways were weighed. The maintainer chose the first.

1. **Model the merged config only (chosen).** The merged config has a fixed shape, one
   producer and several readers, which is the case a model serves. Both directions of the
   library get real use.
2. **Model every schema, the per-source ones included.** Rejected. A per-source schema
   takes `base_dir` and `check_paths` when the run starts, and must keep an unset key apart
   from `None` so that the merge does not overwrite a lower source. A model is a class,
   and `FilterField` takes no argument at validation time. The Filters guide says to keep
   a `FilterMapper` in these cases. This approach would find more faults in the library
   and leave paddock with code it should not keep.
3. **Model only small values, such as the `agent` table or a server's settings.**
   Rejected. It leaves the readers on dict access, so paddock gains little, and it
   exercises `FilterField` on two or three fields.

## Design

### The dependency

Add `phx-filters-pydantic>=1.0.0b1,<2` to `[project]`'s dependencies in
`pyproject.toml`, and `phx-filters-pydantic = false` to `[tool.uv]`'s
`exclude-newer-package`. The lower bound names the beta, as the `phx-filters` bound
does, so that uv resolves a pre-release. pydantic arrives through this package, so
paddock declares no bound of its own on it.

### The model

A new module, `src/paddock/config/model.py`, holds the models. Each sets
`extra="forbid"` and `frozen=True`.

- `Config` has the fields that `CONFIG_FIELDS` names: `agent`, `agents`, `build`,
  `image`, `network` and `volumes`.
- `AgentChoice`, `AgentSettings` and `BuildConfig` are the nested models for `agent`,
  one `agents` entry and `build`. The existing `AgentChoice` class in
  `config/agent_choice.py` is a builder of dicts for the sources. Rename one of the two
  so that the name means one thing.
- A nested model replaces the `FilterMapper` or custom filter that validates the same
  table today. So `agent`, `agents` and `build` are typed as their models and have no
  chain of their own.
- A leaf field keeps its existing chain, wrapped in `FilterField`, wherever the chain
  does more than a type hint does: `image`, `build.policy`, `extra_args` and the two
  halves of `agent`. A field whose chain only checks a type has the type hint alone.
- `volumes` gets a chain that checks each container path spec with `Volume` and leaves
  the host paths as they are. It does not use `VolumeMap`, which looks up each host
  path.
- The defaults that `ConfigLoader._apply_defaults` sets move onto the fields: client
  `claude`, the unnamed server, empty `volumes`, and for a `build` table empty `args`, no
  `context` and policy `if-missing`.
- A key that is absent from today's merged dict, because `DropEmpty` strips it, becomes
  a field with a default: `None` for `build`, `network` and `build.dockerfile`, and an
  empty dict for `agents`. Readers that test `config.get("build")` test
  `config.build` for `None`. In `AgentSettings`, `extra_args` defaults to an empty
  list and `server` to an empty dict.

The merged pass does not anchor or look up host paths again. Each source has already
made its paths absolute and checked them, and the model cannot take `base_dir`. This
limit goes on the findings list.

`agents.<name>.server` stays a dict in `AgentSettings`. Each source has validated it
with `_server_settings_schema`, and `ServerSettings.from_config` reads it with `.get`.

### The loader

`ConfigLoader.resolve` validates the merged dict with
`f.FilterRunner(PydanticModel(Config), merged)`, in place of
`standard_config_schema(merged=True)`. An invalid merged config still raises the same
`ExceptionGroup` through `_error_group`, with keys such as `final:build.policy`.
`standard_config_schema` loses its `merged` argument, and `ConfigSchema` goes if nothing
outside the tests calls it.

The loader resolves the server half of `agent` on a copy of the model, because the
model is frozen. `model_copy(update=...)` does not validate the new value, which is
safe here because the loader takes it from a registry. `_extra_args`, `_server_settings` and `_warn_unknown_agent_settings`
read attributes. The warning uses `model_fields_set` to tell a setting that was given
from one that was defaulted.

### The readers

`__main__.py`, `docker/builder.py` and `docker/factory.py` move from
`config["image"]` to `config.image`. No agent reads the config.
`ImageSourceFactory.from_config` takes a `BuildConfig`, so that the factory has one
input type. `docker/server.py` also calls the factory, with the `build` table that
`ServerSettings` holds. `ServerSettings._build` resolves that table's paths and applies
its defaults today, and returns a dict. It returns a `BuildConfig` instead. `ServerSettings.from_config`
keeps taking the server's own table.

### What a user sees

Only the errors for an invalid merged config change, in three ways:

- pydantic's own messages replace some of today's, such as `Field required` for a
  missing `image`.
- A chain's message gains the prefix `Value error, `.
- `FilterField` reports one error for each field. Where a chain reports errors under
  sub-keys, such as `[final:volumes./host]`, they become one `[final:volumes]` line
  that joins the messages, each after its sub-key.

Each source validates its own config before the merge, under its own key, so most
invalid values never reach the merged pass.

The user docs quote the error for a run with no `image`,
`[final:image] Non-empty value expected.`, in `docs/usage/configuration.rst` and
`docs/upgrading_to_v2.rst`. That error becomes `[final:image] Field required`. Update
each quotation to the text paddock prints, read from a real run. The same message under
a source's key, such as `[project_toml:image]`, does not change. All three changes go
on the findings list, since a chain's errors do not survive the trip through pydantic
unchanged.

## Verification

- The existing suite passes. Most of the test changes are mechanical and large:
  `test/config/test_loader.py` subscripts `config` throughout, and
  `test/docker/test_builder.py` and `test/docker/test_factory.py` build the config as a
  dict. `test/docker/test_server.py` and `test/config/test_server_settings.py` hold a
  server's `build` table as a dict.
- The merged cases in `test/config/test_schema.py`, which run through `ConfigSchema` or
  `merged=True`, move to a new `test/config/test_model.py` and run against the model.
  None is dropped: each case that still describes the merged config keeps a test.
- New tests cover what a dict never had: defaults, a frozen instance, an unknown key,
  and each nested model.
- The test count from `uv run pytest --collect-only -q` does not fall.
- `uv run mypy src test` passes with no new `type: ignore` for a reader.
- The `e2e-testing` skill runs real `paddock` against Docker.

## Left to the builder

- Which of the two `AgentChoice` names changes, and to what.
- The type of `build.args`, read from what the sources produce today.
- Where the findings list lives while the work is in progress. It reaches the
  maintainer in the pull request description.
