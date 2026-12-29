---
status: Accepted
date: 2026-12-29
scope: [src/paddock/config/, src/paddock/__main__.py, src/paddock/docker/, pyproject.toml]
summary: The loader's merged pass validates into a frozen pydantic model that forbids extra keys (phx-filters-pydantic), run through PydanticModel in a FilterRunner, and readers use its attributes; the model looks up no host path and shares no filter instance with a schema; the per-source schemas, the allowlist and the merge stay FilterMappers over dicts, not models, and no model is built at run time to take a per-run argument.
revisit-when: FilterField or PydanticModel can pass a per-run argument, such as a base directory, to a chain; the model and the per-source schema are found to disagree about the config's shape; a consumer needs a filter's error code or sub-key from the merged pass; phx-filters-pydantic stops being maintained.
---

# 031: Validate the Merged Config as a Pydantic Model

## Context

[ADR 003][] loads config in four phases. Each source validates its own config with
`standard_config_schema(merged=False)`, the loader merges the results, and a final pass
validates the merged dict with `standard_config_schema(merged=True)`. The rest of
paddock then reads that dict by key, as `config["image"]` or `config.get("network")`.
A type checker sees `dict[str, Any]`, so it accepts a misspelt key, and each reader
restates the defaults for a key that may be absent.

[`phx-filters-pydantic`][] connects the Filters library that paddock already uses to
[pydantic][]. Its `FilterField` runs a filter chain as the validation for one field of
a model. Its `PydanticModel` is a filter that validates a value against a model. The
maintainer asked for paddock to adopt the package as the last end-to-end test before
Filters v4 and Pydantic Filters v1 reach general availability, and chose the extent
recorded here over modelling every schema.

Premises, and what each was checked against:

- **A chain in a model field cannot take an argument for one run.** `FilterField` fixes
  its chain when the class is defined, or calls a callable that takes no argument
  ([`_filter_field.py`][]). A per-source schema takes `base_dir` and `check_paths` for
  each run ([ADR 012][], [ADR 014][]).
- **Nothing reads a per-source config dict by name.** The allowlist and the merge walk each
  source's dict by key (`allowlist.py`, `ConfigLoader._deep_merge`), with unset keys
  stripped by `DropEmpty` so that the merge does not overwrite a lower source. A model
  can give the same dict through `model_dump(exclude_unset=True)`, which a throwaway
  model confirmed on 2026-12-29, so this premise does not rule a model out. It means a
  per-source model's types would reach no reader.
- **The merged pass looks up no path that a source has not already looked up.** Every
  source passes its own base directory to its schema (`src/paddock/config/sources/`),
  and the merge combines validated values without changing them.
- **Errors from a model keep their field path but not their filter detail.** Run
  through `PydanticModel`, an invalid nested field reports under a dotted key such as
  `build.policy`. `FilterField` joins a field's filter errors into one message and
  drops their codes, and pydantic prefixes that message with `Value error, `. A
  throwaway model run against `phx-filters-pydantic` 1.0.0b1 on 2026-12-29 showed all
  three.
- **Both packages are pre-releases.** Paddock already depends on `phx-filters`
  4.0.0b1. `phx-filters-pydantic` 1.0.0b1 was on PyPI on 2026-12-29.
- **The package adds about 40 ms to start-up.** `python -X importtime` gave about
  57 ms for `import filters` and about 98 ms for `import filters_pydantic`, which
  imports both, over three runs in a cloud container on 2026-12-29. The figure leaves
  out the time pydantic takes to build each model's schema when its class is defined.

## Options

### Option 1: Do nothing

Keep the merged config a dict, validated by `standard_config_schema(merged=True)`.

**Pros:** No new dependency. Error text does not change.
**Cons:** Readers stay untyped. The libraries get no end-to-end test from paddock.
**Risks:** A defect in either library reaches general availability unfound.

### Option 2: Model the merged config only (Accepted)

A frozen `Config` model, with nested models for `agent`, each `agents` entry and
`build`, replaces the merged mode of `standard_config_schema`. A leaf field keeps its
chain in a `FilterField`. The loader validates the merged dict with
`f.FilterRunner(PydanticModel(Config), merged)` and readers use attributes. The
per-source schemas, the allowlist and the merge are unchanged.

**Pros:** Defaults live in one place, on the fields.
**Cons:** The config's shape is written twice, once in the per-source schema and once
in the model. The merged pass no longer looks up host paths. Every run pays the
start-up cost of pydantic.
**Risks:** The two descriptions of the shape drift apart. A path that a source
accepted and that disappears before the merged pass is no longer caught there.

### Option 3: Model every schema

The per-source schemas become models too, and the sources return model instances.

**Pros:** One description of the config's shape.
**Cons:** A model built at run time for each `base_dir` has no static type. The other
way to give a source its base directory is a second step after the model that anchors
and looks up each path, which splits one field's validation in two. Either way each
source dumps its model back to a dict for the allowlist and the merge, so the types
reach no reader.
**Risks:** A dump that forgets `exclude_unset` overwrites a lower source's values with
defaults, and no error reports it.

### Option 4: Model only small values

Model the `agent` table or a server's settings, and leave the merged config a dict.

**Pros:** The smallest change.
**Cons:** Readers stay on dict access.
**Risks:** Too few fields use the library to test it.

## Decision

Option 2. The merged config has a fixed shape, one producer and several readers, which
is the case a model serves. It is also the only schema that takes nothing per run,
once the path lookups it repeated are left to the sources. Running the model through
`PydanticModel` keeps one error path in the loader and uses both halves of the
library.

Option 3 pays for models whose types nothing reads, and has no clean answer to the
first premise. Option 4 gives paddock too little to justify a dependency.

Three rules bind the model:

- Every model sets `extra="forbid"`. Without it pydantic drops an unknown key in
  silence, where the mapper it replaces reported one.
- The model looks up no host path and anchors none. A `Filepath` in a model field
  would resolve against the process cwd, which ADR 012 rules out.
- A chain in a `FilterField` builds its own filters: a filter class, a macro, or a
  callable that builds every filter. It never holds a filter instance that a
  `FilterMapper`, a `FilterRepeater` or another chain also holds, wherever that one
  is defined. The [Filters guide][] shows that a shared instance files
  its errors under the wrong key, even on one thread.

This decision narrows three statements in earlier ADRs, each of which otherwise
stands, so neither ADR is superseded:

- ADR 003's "Two-mode `standard_config_schema(merged)`", and the sentence in its
  Option 2 that the final merge pass uses `standard_config_schema(merged=True)`. The
  macro keeps only its per-source mode.
- ADR 003's `CONFIG_FIELDS` as the single source of truth that `schema.py` is checked
  against. The model is checked against it too.
- ADR 012's "every source and the merged-config pass name it explicitly", and its
  consequence about "the merged-config pass that re-runs the schema". Every source
  still names its base directory. The merged pass takes none, because it looks up no
  path.

`agents.<name>.server` stays a dict inside the model. [`ServerSettings`][] already
turns the chosen server's table into a typed object ([ADR 019][]), and it does so after
the merged pass.

## Consequences

- `phx-filters-pydantic` and pydantic become runtime dependencies, the first at a
  pre-release until 1.0.0. `exclude-newer-package` exempts it, as
  [`project.md`][] requires for a todofixthis package.
- An invalid merged config reports different text: pydantic's own message for a
  missing or mistyped field, the `Value error, ` prefix on a chain's message, and one
  line for each field where a chain reported several sub-keys. The user docs quote the
  missing-`image` error and change with it. A source's own errors do not change.
- [`CONFIG_FIELDS`][] gains a third description to agree with. The test that checks
  `schema.py` against it checks the model too.
- A new top-level config key needs a field on the model as well as an entry in the
  per-source schema. Without the field, the merged pass rejects the key as an extra
  input, so the omission fails on first use.
- The merged pass looks up no path. A check that needs the whole merged config and the
  disk belongs after the model, as `ServerSettings` does it.
- `frozen=True` stops a reader assigning to a field, but not changing a dict or a list
  that a field holds. The loader resolves the server half of `agent` after validation,
  so it stores the result with `model_copy(update=...)`, which does not validate.
- [ADR 017][]'s warning tested whether an `agents` entry held `extra_args`. A model
  field always has a value, so the warning reads `model_fields_set` instead.

[ADR 003]: 003-load-config-through-a-registry-of-sources.md
[ADR 012]: 012-resolve-relative-config-paths-against-the-workdir.md
[ADR 014]: 014-check-host-paths-only-in-the-matching-projects-entry.md
[ADR 017]: 017-configure-agents-in-an-agents-table.md
[ADR 019]: 019-run-one-shared-container-per-agent-server.md
[`CONFIG_FIELDS`]: ../../src/paddock/config/fields.py
[Filters guide]: https://filters.readthedocs.io/en/latest/pydantic.html
[`_filter_field.py`]: https://github.com/todofixthis/filters-pydantic/blob/main/src/filters_pydantic/_filter_field.py
[`phx-filters-pydantic`]: https://github.com/todofixthis/filters-pydantic
[`project.md`]: ../../.agents/rules/project.md
[pydantic]: https://docs.pydantic.dev/
[`ServerSettings`]: ../../src/paddock/config/server_settings.py
